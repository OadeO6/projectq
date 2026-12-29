"""Words that go again: what is too fast, what leaps on and comes back, what is speech, and what is there twice."""

from dataclasses import replace

import pytest
from projectq_engine.listening.decoding.heard import Tables
from projectq_engine.listening.decoding.times import outside_pauses
from projectq_engine.listening.passes.doubles import without_doubles
from projectq_engine.listening.passes.fast import without_words_too_fast
from projectq_engine.listening.passes.returns import without_leaps_on
from projectq_engine.listening.passes.speech import without_speech
from projectq_engine.listening.words import READ, RETURNS, Word
from voices import Voice, after, at_the_times_of, letters, new, places, without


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


@pytest.mark.parametrize("breath", [False, True])
def test_a_word_that_jumps_back_alone_goes(tables: Tables, breath: bool) -> None:
    voice = Voice(tables).verse(36, 12, 1, 6)
    start = voice.now
    voice.hold(0.4)
    alone = Word(voice.said[0].number, start, voice.now - 0.1)
    if breath:
        voice.pause(0.3)
    voice.verse(36, 12, 7, 10)
    found = after(without_words_too_fast, voice, [*voice.said[:6], alone, *voice.said[6:]], reads="قد")
    assert (alone.number in [word.number for word in found[1:]]) is breath


# on in the verse, and back


def leapt_on(voice: Voice, first: int, count: int, by: str = "search") -> list[Word]:
    """The words of the voice, but some of them read as the ninth word of their verse and those after it."""
    words = [replace(word) for word in voice.said]
    ninth = voice.said[0].number + 8
    for n, word in enumerate(words[first : first + count]):
        word.number, word.by = ninth + n, by
    return words


def test_a_leap_on_and_back_is_the_words_in_between(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 8)
    found = after(without_leaps_on, voice, leapt_on(voice, 3, 2))
    assert at_the_times_of(found, voice.said) and [word.number for word in new(found, RETURNS)] == [
        word.number for word in voice.said[3:5]
    ]


def test_a_leap_that_was_read_is_a_leap(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 8)
    words = leapt_on(voice, 3, 2, by=READ)
    assert [w.number for w in after(without_leaps_on, voice, words)] == [w.number for w in words]


def test_a_leap_whose_words_are_heard_is_a_leap(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 3).verse(36, 12, 9, 10).verse(36, 12, 4, 8)
    assert places(voice, after(without_leaps_on, voice, voice.said)) == "36:12:1-3 36:12:9-10 36:12:4-8"


def test_a_leap_after_a_breath_is_a_leap(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 3).pause(0.4).verse(36, 12, 4, 8)
    assert not new(after(without_leaps_on, voice, leapt_on(voice, 3, 2)), RETURNS)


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
