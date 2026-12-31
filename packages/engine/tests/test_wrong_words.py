"""Words that go again: what is too fast, what leaps on and comes back, what is speech, and what is there twice."""

from dataclasses import replace
from types import SimpleNamespace
from typing import Any

import pytest
from projectq_engine.listening.decoding.heard import Tables
from projectq_engine.listening.decoding.times import outside_pauses
from projectq_engine.listening.passes.doubles import without_doubles
from projectq_engine.listening.passes.fast import without_words_too_fast
from projectq_engine.listening.passes.returns import without_leaps_on
from projectq_engine.listening.passes.speech import _against, without_speech
from projectq_engine.listening.words import READ, RETURNS, SEARCH, Word
from voices import Voice, after, at_the_times_of, new, places, without

from tests.parity.quran import letters


def squeezed(voice: Voice, numbers: range, start: float, end: float) -> list[Word]:
    """Words that the search put into a held sound."""
    each = (end - start) / len(numbers)
    return [Word(number, start + n * each, start + (n + 1) * each) for n, number in enumerate(numbers)]


# too fast


def held_after_three(tables: Tables, seconds: float) -> tuple[Voice, list[Word]]:
    """A voice that holds a sound after 36:12:3 and goes on with the seventh word, with three words over it."""
    voice = Voice(tables).verse(36, 12, 1, 3)
    start = voice.now
    voice.hold(seconds)
    more = squeezed(voice, range(voice.said[-1].number + 1, voice.said[-1].number + 4), start, voice.now - 0.02)
    voice.verse(36, 12, 7, 10)
    return voice, [*voice.said[:3], *more, *voice.said[3:]]


def test_words_that_are_too_fast_go_if_nobody_reads_them(tables: Tables) -> None:
    voice, words = held_after_three(tables, 0.6)
    assert at_the_times_of(after(without_words_too_fast, voice, words), voice.said, 0)


def test_no_gap_is_left_in_one_flow(tables: Tables) -> None:
    voice, words = held_after_three(tables, 0.2)
    assert len(after(without_words_too_fast, voice, words)) == len(words)


@pytest.mark.parametrize("by_reading", [True, False])
def test_a_word_that_a_model_wrote_stays(tables: Tables, by_reading: bool) -> None:
    voice, words = held_after_three(tables, 0.6)
    fourth = words[3]
    fourth.by = READ if by_reading else fourth.by
    assert (fourth.number in [w.number for w in after(without_words_too_fast, voice, words)]) is by_reading


def test_a_text_of_another_sound_says_nothing(tables: Tables) -> None:
    voice, words = held_after_three(tables, 0.6)
    assert len(after(without_words_too_fast, voice, words, reads="خشض")) == len(words)


def test_a_word_that_is_in_the_whole_text_and_has_time_stays(tables: Tables) -> None:
    voice, words = held_after_three(tables, 1.2)
    said = " ".join(letters(tables.quran.words[word.number]) for word in voice.said)
    whole = " ".join(letters(tables.quran.words[word.number]) for word in words)
    left = after(without_words_too_fast, voice, words, reads=said, whole=whole)
    long_enough = [w for w in words[3:6] if w.length >= 0.055 * len(tables.writing.letters(w.number))]
    assert long_enough and [w.number for w in left if w.number in {w.number for w in words[3:6]}] == [
        w.number for w in long_enough
    ]


@pytest.mark.parametrize(
    ("back_to", "before", "then", "following", "reads", "goes"),
    [
        (1, 0, 0, 7, "قد", True),
        (1, 0, 0.3, 7, "قد", False),  # after a breath he may go anywhere
        (1, 0.7, 0, 7, "قد", False),  # it is not in one flow with them
        (4, 0, 0, 7, "قد", False),  # so near is a word that was misread
        (1, 0, 0, 2, "قد", False),  # he goes on from there
        (1, 0, 0, 5, "قد", False),  # and here he repeats something
        (1, 0, 0, 7, "انا قد", False),  # it is written
        (1, 0, 0, 7, "", False),  # nothing is
    ],
)
def test_a_word_that_jumps_back_alone_goes(
    tables: Tables, back_to: int, before: float, then: float, following: int, reads: str, goes: bool
) -> None:
    voice = Voice(tables).verse(36, 12, 1, 6).hold(before)
    start = voice.now
    voice.hold(0.4)
    alone = Word(voice.said[back_to - 1].number, start, voice.now - 0.1)
    if then:
        voice.pause(then)
    voice.verse(36, 12, following, following + 3)
    given = [*voice.said[:6], alone, *voice.said[6:]]
    found = after(without_words_too_fast, voice, given, reads=reads or "x")
    assert len(found) == len(given) - goes


# on in the verse, and back


def leapt_on(voice: Voice, leaps: dict[int, int], by: str = SEARCH) -> list[Word]:
    """The words of the voice, but some of them, by their places in what was said, as other words of 36:12."""
    first = voice.tables.quran.start[(36, 12)] - 1
    return [
        replace(word, number=first + leaps[n], by=by) if n in leaps else replace(word)
        for n, word in enumerate(voice.said)
    ]


def test_a_leap_on_and_back_is_the_words_in_between(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 8)
    found = after(without_leaps_on, voice, leapt_on(voice, {3: 9, 4: 10}))
    assert at_the_times_of(found, voice.said)
    assert [word.number for word in new(found, RETURNS)] == [word.number for word in voice.said[3:5]]


@pytest.mark.parametrize(
    ("before", "inside", "then", "leaps", "by"),
    [
        (0, 0, 0, {3: 9, 4: 10}, READ),  # who wrote it heard it
        (1.6, 0, 0, {3: 9, 4: 10}, SEARCH),  # too far from the word before
        (0, 0.6, 0, {3: 9, 4: 10}, SEARCH),  # these are no group
        (0, 0, 2.1, {3: 9, 4: 10}, SEARCH),  # it is long until he comes back
        (0, 0, 0, {3: 9, 4: 12}, SEARCH),  # he leaps on again
    ],
)
def test_other_leaps_are_leaps(
    tables: Tables, before: float, inside: float, then: float, leaps: dict[int, int], by: str
) -> None:
    voice = Voice(tables).verse(36, 12, 1, 3).hold(before).verse(36, 12, 4, 4).hold(inside).verse(36, 12, 5, 5)
    voice.hold(then).verse(36, 12, 6, 8)
    assert not new(after(without_leaps_on, voice, leapt_on(voice, leaps, by)), RETURNS)


def test_a_verse_may_begin_with_a_leap(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 11).verse(36, 12, 1, 5)
    assert not new(after(without_leaps_on, voice, leapt_on(voice, {len(voice.said) - 5: 9})), RETURNS)


def test_a_leap_whose_words_are_heard_is_a_leap(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 3).verse(36, 12, 9, 10).verse(36, 12, 4, 8)
    assert places(voice, after(without_leaps_on, voice, voice.said)) == "36:12:1-3 36:12:9-10 36:12:4-8"


def test_a_leap_after_a_breath_is_a_leap(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 3).pause(0.4).verse(36, 12, 4, 8)
    assert not new(after(without_leaps_on, voice, leapt_on(voice, {3: 9, 4: 10})), RETURNS)


# speech

TALK = "شكرا جزيلا لكم جميعا على حضوركم اليوم معنا"


def over(voice: Voice, numbers: range, start: float) -> list[Word]:
    return squeezed(voice, numbers, start, voice.now - 0.1)


def test_words_over_another_text_go(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12).pause(1)
    start, first = voice.now, tables.quran.start[(36, 20)]
    voice.talk(TALK).pause(1)
    found = after(without_speech, voice, [*voice.said, *over(voice, range(first, first + 4), start)])
    assert at_the_times_of(found, voice.said, 0)


def test_two_words_that_begin_in_one_pause_are_judged_in_the_order_in_which_they_are_shown(tables: Tables) -> None:
    """The longer one goes on after the pause, so it is shown after the other. In its old place it would be the word
    before, and 36:20:1 would go on from nothing."""
    voice = Voice(tables).verse(36, 12).pause(1).talk(TALK)
    breath = voice.now
    voice.pause(1.2).talk(TALK).pause(1)
    first, spoken = tables.quran.start[(36, 20)], breath + 1.2
    long, short = Word(first + 1, breath + 0.1, spoken + 2), Word(first, breath + 0.2, breath + 0.4)
    found = after(without_speech, voice, [*voice.said, long, short, Word(first + 2, spoken + 2.1, spoken + 2.6)])
    assert at_the_times_of(found, voice.said, 0)


@pytest.mark.parametrize(("clear", "goes"), [(0.95, True), (0.7, False)])
def test_a_phrase_in_the_middle_of_speech_goes_if_the_recording_is_clear(
    tables: Tables, clear: float, goes: bool
) -> None:
    """The words that are heard a little differently are what tells it from a recited phrase."""
    voice = Voice(tables).verse(36, 12, clear=clear).pause(1).talk(TALK, clear)
    voice.verse(36, 20, 1, 1, clear).talk("خش", clear).verse(36, 20, 3, 3, clear).talk(TALK, clear).pause(1)
    first = tables.quran.start[(36, 20)]
    second = Word(first + 1, voice.said[-2].end, voice.said[-1].start)
    found = after(without_speech, voice, [*voice.said, second])
    assert len(found) == len(voice.said) + (-2 if goes else 1)


def test_a_verse_in_one_breath_with_speech_stays(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12).pause(1).talk(TALK).verse(36, 20).talk(TALK).pause(1)
    assert len(after(without_speech, voice, voice.said)) == len(voice.said)


def test_a_fragment_goes_with_the_speech_that_it_goes_on_from(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12).pause(1)
    start, first = voice.now, tables.quran.start[(36, 20)]
    voice.talk(TALK)
    speech = over(voice, range(first, first + 4), start)
    voice.pause(0.5).hold(0.4)
    fragment = Word(first + 4, voice.now - 0.4, voice.now)
    voice.pause(1)
    assert at_the_times_of(after(without_speech, voice, [*voice.said, *speech, fragment]), voice.said, 0)
    assert len(after(without_speech, voice, [*voice.said, fragment])) == len(voice.said) + 1


def heard(**about: Any) -> Any:
    """What is written in the sound of a group of ten letters: its own, if nothing else is given."""
    usual = {"first": 1, "last": 2, "start": 0, "end": 1, "own": 10, "written": 10}
    return SimpleNamespace(**{**usual, "sure": 0.98, "explains": 1.0, "cost": 0.0, "others": 0, **about})


@pytest.mark.parametrize(
    ("about", "wrong"),
    [
        ({}, False),
        ({"written": 19, "explains": 0.5}, True),  # much more is written than its own
        ({"written": 17, "explains": 0.52}, False),
        ({"written": 19, "explains": 0.6}, False),
        ({"own": 4, "written": 9, "explains": 0.5}, False),  # five letters are not much more
        ({"explains": 0.5, "cost": 3}, True),  # half of it is something else, and likelier
        ({"explains": 0.5, "cost": 2.9}, False),
        ({"explains": 0.51, "cost": 3}, False),
        ({"explains": 0.35, "cost": 2}, True),
        ({"explains": 0.35, "cost": 1.9}, False),
        ({"explains": 0.36, "cost": 2}, False),
        ({"own": 5, "written": 5, "explains": 0.3, "cost": 5}, False),  # so few letters say nothing
        ({"written": 7, "explains": 0.3, "cost": 5}, False),  # nor if little is written
        ({"others": 5, "cost": 2}, True),  # in the middle of speech, and not quite the same
        ({"others": 5, "explains": 0.74}, True),
        ({"others": 5, "explains": 0.75, "cost": 1.9}, False),
        ({"others": 4, "cost": 2}, False),
        ({"own": 31, "written": 31, "others": 5, "cost": 2}, False),  # so long a phrase is recited
    ],
)
def test_what_speaks_against_a_group(about: dict[str, Any], wrong: bool) -> None:
    fits = heard(first=100, last=105, start=50, end=55, own=40, written=40)
    assert _against([heard(**about), fits]) == [wrong, False]


@pytest.mark.parametrize(
    ("sure", "clear"), [((0.86, 0.86), True), ((0.84, 0.84), False), ((0.99, 0.6), True), ((0.6, 0.99), False)]
)
def test_an_unclear_recording_speaks_against_nothing(sure: tuple[float, float], clear: bool) -> None:
    """By the groups that fit; the first one has twice as many letters, and counts so much more."""
    fit = [heard(first=n, last=n, own=own, sure=s) for n, own, s in zip((50, 90), (40, 20), sure, strict=True)]
    assert _against([*fit, heard(explains=0.3, cost=5, sure=0.1)]) == [False, False, clear]


def in_speech(first: int, start: float) -> Any:
    return heard(first=first, last=first + 1, start=start, end=start + 1, others=9, cost=2)


@pytest.mark.parametrize(
    ("groups", "wrong"),
    [
        ([heard(), in_speech(3, 1.5), heard(first=5, last=6, start=3)], [False] * 3),  # between recited words
        ([heard(), in_speech(3, 1.5), in_speech(5, 3), heard(first=7, last=8, start=4.5)], [False] * 4),
        ([heard(), in_speech(4, 1.5), heard(first=6, last=7, start=3)], [False, True, False]),  # one is left out
        ([heard(), in_speech(3, 4.5), heard(first=5, last=6, start=6)], [False, True, False]),  # not one after another
        ([in_speech(3, 1.5), heard(first=5, last=6, start=3)], [True, False]),
        ([heard(others=9, cost=2), in_speech(3, 1.5), heard(first=5, last=6, start=3)], [True, True, False]),
        # Fragments beside speech, by the group that the text goes on with
        ([in_speech(1, 0), heard(first=3, last=3, own=8, start=1.5)], [True, True]),
        ([in_speech(1, 0), heard(first=3, last=3, own=9, start=1.5)], [True, False]),
        ([in_speech(1, 0), heard(first=3, last=3, own=9, written=4, start=1.5)], [True, True]),
        ([in_speech(1, 0), heard(first=3, last=3, own=8, start=2.1)], [True, False]),  # too far away
        ([in_speech(1, 0), heard(first=6, last=6, own=8, start=1.5)], [True, False]),  # it does not go on from it
        ([heard(first=1, last=1, own=8), in_speech(2, 1.5)], [True, True]),
        ([heard(), heard(first=3, last=3, own=8, start=1.5), in_speech(4, 2.7)], [False, False, True]),
        # Two weak ones that both do not fit
        (
            [heard(own=8, cost=2, explains=0.6), heard(first=3, last=3, own=8, cost=2, explains=0.6, start=1.5)],
            [True] * 2,
        ),
        ([heard(own=8, cost=2, explains=0.6), heard(first=3, last=3, own=8, cost=2, start=1.5)], [False] * 2),
        ([heard(own=8, cost=1.9, explains=0.6), heard(first=3, last=3, own=8, cost=2, start=1.5)], [False] * 2),
        # And one that stands alone
        ([heard(own=8, written=3, explains=0.5)], [True]),
        ([heard(own=8, written=4, explains=0.5)], [False]),
        ([heard(own=8, written=1, explains=0.5)], [False]),
        ([heard(own=8, written=3, explains=0.6)], [False]),
    ],
)
def test_groups_speak_for_each_other_and_against(groups: list[Any], wrong: list[bool]) -> None:
    far = heard(first=900, last=905, start=500, end=505, own=40, written=40)
    assert _against([*groups, far]) == [*wrong, False]


# one word or two


def twice(voice: Voice, n: int, second: tuple[float, float]) -> list[Word]:
    """A copy of a word beside it."""
    return sorted([*voice.said, Word(voice.said[n].number, *second)], key=lambda word: word.start)


def test_a_held_word_is_one(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 4)
    end = voice.now
    voice.hold(1.5)
    copy = end + 0.3, voice.now
    voice.verse(36, 12, 5, 6)
    found = after(without_doubles, voice, twice(voice, 3, copy))
    assert at_the_times_of(found, voice.said) and not any(word.breathes for word in found)


@pytest.mark.parametrize("stray", [None, 0.2, 0.6])
def test_a_word_with_a_breath_inside_is_one_and_goes_on_after_it(tables: Tables, stray: float | None) -> None:
    voice = Voice(tables).verse(36, 12, 1, 3).talk("المو").pause(0.6).talk("تى").verse(36, 12, 5, 6)
    number, (third, fifth) = voice.said[2].number + 1, voice.said[2:4]
    pause = third.end + 0.6
    halves = [Word(number, third.end + 0.1, pause), Word(number, pause + 0.6, fifth.start - 0.1)]
    other = [Word(tables.quran.start[(2, 254)], pause + 0.6, pause + 0.6 + stray)] if stray else []
    if stray:
        halves[1].start = other[0].end
    found = after(without_doubles, voice, sorted([*voice.said, *halves, *other], key=lambda word: word.start))
    whole = [word for word in found if word.number == number]
    if stray == 0.6:  # a real word between them
        assert len(whole) == 2
        return
    assert len(whole) == 1 and whole[0].breathes and whole[0].end > pause + 0.6
    (shown,) = [word for word in outside_pauses(found, voice.flow, tables.quran) if word.number == number]
    assert (shown.start, shown.end) == (whole[0].start, whole[0].end)


def test_a_word_that_is_said_twice_is_two(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 4).hold(0.5).verse(36, 12, 4, 6)
    assert len(after(without_doubles, voice, voice.said)) == len(voice.said)


def test_the_same_word_after_others_is_a_repetition(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 3)
    words = [*voice.said, replace(voice.said[1], start=voice.now, end=voice.now + 1)]
    voice.hold(1.2)
    assert len(after(without_doubles, voice, words)) == 4
    assert len(after(without_doubles, voice, without(voice, 0, 2))) == 1
