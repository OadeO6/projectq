"""The passes that complete the last round: what the text says must be there, and the sound does not deny."""

from collections.abc import Callable, Sequence
from dataclasses import replace
from typing import Any

import pytest
from projectq_engine.listening.decoding.heard import Tables
from projectq_engine.listening.passes.look_alikes import without_look_alikes
from projectq_engine.listening.passes.onward import with_missing_words
from projectq_engine.listening.passes.recording import SPEECH, Recording, Removed
from projectq_engine.listening.passes.surah_openings import with_surahs_from_the_first_word
from projectq_engine.listening.passes.too_early import with_early_words_later
from projectq_engine.listening.words import EXPECTED, MISSING, OPENING, Word
from voices import Answers, Said, Voice, after, as_said, at_the_times_of, new, places, without

Say = Callable[[Voice, float], Voice]
"""Says something. The number is how clear one part of it is."""


def heard_by(tables: Tables, say: Say, *clear: float) -> list[Voice]:
    """The same recording as models hear it to which that part is so clear."""
    return [say(Voice(tables), one) for one in clear]


def run(one: Any, voice: Voice, words: Sequence[Word], hard: bool = False, **answers: Any) -> tuple[str, Recording]:
    recording = Recording(tables=voice.tables, heard=voice.heard, asked=Answers(voice, **answers), first_words=words,
                          seed=1, is_hard=hard)  # fmt: skip
    return places(voice, one([replace(word) for word in words], recording)), recording


# Between two words


def test_words_that_are_missing_in_a_verse_are_put_back(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12)
    found = after(with_missing_words, voice, without(voice, 4, 5))
    assert at_the_times_of(found, voice.said) and new(found, MISSING) == found[4:6]


def test_a_word_that_was_held_over_them_gives_their_time_back(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12)
    words = without(voice, 4, 5)
    held = [replace(word, end=words[4].start) if n == 3 else word for n, word in enumerate(words)]
    assert at_the_times_of(after(with_missing_words, voice, held), voice.said)


@pytest.mark.parametrize("pause", [0, 0.5])
def test_words_that_were_left_out_stay_out(tables: Tables, pause: float) -> None:
    voice = Voice(tables).verse(36, 12, 1, 4).pause(pause).verse(36, 12, 7, 10)
    assert new(after(with_missing_words, voice, voice.said), MISSING) == []


def test_nobody_knows_what_is_missing_between_two_surahs_or_over_forty_words(tables: Tables) -> None:
    for first, then in (((36, 12), (24, 4)), ((36, 1), (36, 12))):
        voice = Voice(tables).verse(*first).hold(3).verse(*then)
        assert places(voice, after(with_missing_words, voice, voice.said)) == places(voice, voice.said)


def a_verse_with_a_dull_part(voice: Voice, clear: float) -> Voice:
    return voice.verse(24, 4, 1, 4).verse(24, 4, 5, 11, clear=clear).verse(24, 4, 12)


def test_the_second_model_may_hear_them(tables: Tables) -> None:
    dull, clear = heard_by(tables, a_verse_with_a_dull_part, 0.0, 0.95)
    words = without(dull, *range(4, 11))
    found, _ = run(with_missing_words, dull, words, second=clear)
    assert found == places(clear, clear.said)
    found, _ = run(with_missing_words, dull, words, third=dull)
    assert found == places(dull, words)


def test_the_third_model_is_asked_where_the_other_two_are_deaf(tables: Tables) -> None:
    dull, clear = heard_by(tables, a_verse_with_a_dull_part, 0.0, 0.95)
    words = without(dull, *range(4, 11))
    found, recording = run(with_missing_words, dull, words, third=clear)
    assert found == places(clear, clear.said) and recording.asked.times["third"] == 1  # type: ignore[attr-defined]


def test_it_is_not_asked_where_the_main_model_follows_the_sound(tables: Tables) -> None:
    voice = Voice(tables).verse(24, 4, 1, 4).talk("شكرا جزيلا لكم جميعا على حضوركم").verse(24, 4, 12)
    found, recording = run(with_missing_words, voice, voice.said, third=voice)
    assert found == places(voice, voice.said) and not recording.asked.times["third"]  # type: ignore[attr-defined]


def test_nor_for_more_than_four_minutes(tables: Tables) -> None:
    dull, clear = heard_by(tables, a_verse_with_a_dull_part, 0.0, 0.95)
    recording = Recording(tables, dull.heard, Answers(dull, third=clear), dull.said, seed=1)
    asked = [recording.third_hearing.of(2, 6) is not None for _ in range(42)]
    assert asked == [True] * 40 + [False] * 2, "six seconds each time"


WRONG: dict[str, list[Said]] = {
    "one word": [((2, 254, 3), 0, 1)],
    "two": [((2, 254, 3), 0, 0.5), ((2, 254, 7), 0.5, 1)],
}


@pytest.mark.parametrize("name", WRONG)
def test_words_of_another_place_give_way(tables: Tables, name: str) -> None:
    voice = Voice(tables).verse(36, 12)
    start, length = voice.said[4].start, voice.said[5].end - voice.said[4].start
    wrong = as_said(tables, [(place, start + a * length, start + b * length) for place, a, b in WRONG[name]])
    assert places(voice, after(with_missing_words, voice, [*without(voice, 4, 5), *wrong])) == "36:12:1-14"


def test_but_not_when_they_are_what_is_said(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 4).verse(2, 254, 3, 4).verse(36, 12, 7, 13)
    assert places(voice, after(with_missing_words, voice, voice.said)) == places(voice, voice.said)


def test_letters_in_a_pause_are_an_echo(tables: Tables) -> None:
    """The word is there twice: in the pause, and behind it, where it is said but less clear."""
    voice = Voice(tables).verse(36, 12, 1, 4).pause(1)
    start = len(voice.loud)
    voice.verse(36, 12, 5, 5)
    voice.loud[start:] = [False] * (len(voice.loud) - start)
    voice.pause(0.5).verse(36, 12, 5, 5, clear=0.3).verse(36, 12, 6)
    words = without(voice, 4, 5)
    found = after(with_missing_words, voice, words)
    assert places(voice, found) == "36:12:1-14" and found[4].start == pytest.approx(voice.said[5].start, abs=0.1)


# Beyond the last word and before the first one


@pytest.mark.parametrize(
    ("said", "known"),
    [
        ([(36, 12)], range(5)),
        ([(36, 12)], range(8, 14)),
        ([(36, 12), (36, 13)], range(5)),
        ([(36, 11), (36, 12)], range(16, 21)),
    ],
    ids=["to the end", "from the beginning", "into the next verse", "from the verse before"],
)
def test_the_text_goes_on_where_the_sound_does(tables: Tables, said: list[tuple[int, int]], known: range) -> None:
    voice = Voice(tables)
    for verse in said:
        voice.verse(*verse)
    found = after(with_missing_words, voice, [voice.said[n] for n in known])
    assert at_the_times_of(found, voice.said)


def test_only_as_far_as_it_is_said(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 9).hold(4)
    assert places(voice, after(with_missing_words, voice, voice.said[:5])) == "36:12:1-9"
    voice = Voice(tables).hold(4).verse(36, 12, 5, 13)
    assert places(voice, after(with_missing_words, voice, voice.said[4:])) == "36:12:5-13"


def test_not_after_a_long_silence(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 5).pause(7).verse(36, 12, 6)
    assert places(voice, after(with_missing_words, voice, voice.said[:5])) == "36:12:1-5"


def test_at_an_edge_the_other_models_are_asked_only_when_the_recording_is_hard(tables: Tables) -> None:
    def say(voice: Voice, clear: float) -> Voice:
        return voice.verse(24, 4, 1, 4).verse(24, 4, 5, clear=clear)

    dull, clear = heard_by(tables, say, 0.0, 0.95)
    known, whole = dull.said[:4], places(clear, clear.said)
    assert run(with_missing_words, dull, known, second=clear)[0] == "24:4:1-4"
    assert run(with_missing_words, dull, known, hard=True, second=clear)[0] == whole
    assert run(with_missing_words, dull, known, hard=True, third=clear)[0] == whole


def test_what_is_said_again_is_no_edge(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 5).hold(2).verse(36, 12, 6, 13)
    assert new(after(with_missing_words, voice, voice.said), MISSING) == []


# The first words of a surah


def opened(voice: Voice, known: Sequence[Word], **answers: Any) -> tuple[str, int]:
    """And how many of the new words get a note."""
    found, recording = run(with_surahs_from_the_first_word, voice, known, **answers)
    return found, len(recording.inferred)


def test_nobody_begins_a_surah_with_its_third_word(tables: Tables) -> None:
    voice = Voice(tables).verse(112, 1).verse(112, 2)
    found = after(with_surahs_from_the_first_word, voice, without(voice, 0, 1))
    assert at_the_times_of(found, voice.said) and {word.by for word in found[:2]} == {OPENING}
    clipped = Voice(tables).verse(112, 1, 3).verse(112, 2)
    assert opened(clipped, clipped.said) == (places(clipped, clipped.said), 0)


@pytest.mark.parametrize(
    ("say", "first"),
    [
        (lambda voice: voice.verse(112, 1, 1, 2).pause(1), 2),
        (lambda voice: voice.verse(112, 1, 1, 2, clear=0.0), 2),
        (lambda voice: voice.talk("شكرا جزيلا لكم جميعا على حضوركم"), 0),
        (lambda voice: voice.verse(112, 1, 1, 1), 1),
    ],
    ids=["too far away", "not heard", "something else", "too short"],
)
def test_what_may_be_no_beginning_is_left(tables: Tables, say: Callable[[Voice], Voice], first: int) -> None:
    voice = say(Voice(tables)).verse(112, 1, 3).verse(112, 2)
    known = voice.said[first:]
    assert opened(voice, known)[0] == places(voice, known)


def test_the_second_model_may_hear_the_beginning(tables: Tables) -> None:
    def say(voice: Voice, clear: float) -> Voice:
        return voice.verse(112, 1, 1, 2, clear=clear).verse(112, 1, 3).verse(112, 2)

    dull, clear = heard_by(tables, say, 0.0, 0.95)
    assert opened(dull, dull.said[2:], second=clear)[0] == "112:1:1-4 112:2:1-2"


@pytest.mark.parametrize(("clear", "noted"), [(0.95, 0), (0.002, 4)])
def test_a_surah_that_is_begun_twice_and_once_badly_heard_gets_a_note_for_both(
    tables: Tables, clear: float, noted: int
) -> None:
    voice = Voice(tables).verse(1, 7).verse(112, 1, 1, 2, clear=clear).verse(112, 1, 3).verse(112, 2)
    voice.verse(1, 7).verse(112, 1).verse(112, 2)
    known = without(voice, 9, 10, 24, 25)
    assert opened(voice, known) == (places(voice, voice.said), noted)


def test_a_short_first_verse_may_be_missing_as_a_whole(tables: Tables) -> None:
    voice = Voice(tables).verse(103, 1).hold(0.4).pause(0.6).verse(103, 2).verse(103, 3)
    assert opened(voice, voice.said[1:])[0].startswith("103:1:1-1 103:2:1-")
    other = Voice(tables).verse(36, 12).pause(1).verse(103, 1).hold(0.4).pause(0.6).verse(103, 2).verse(103, 3)
    known = without(other, 13)
    assert "103:1" in opened(other, known)[0], "after another surah too"


@pytest.mark.parametrize(("surah", "heard", "noted"), [(36, "يس", 0), (2, "كهيعم", 1)])
def test_the_letters_after_a_basmala_need_hardly_be_heard(tables: Tables, surah: int, heard: str, noted: int) -> None:
    """Their names are held for two seconds. heard: what the main model writes of them. Of `Alif-Lam-Mim` it is mostly
    something else, and the word gets a note."""
    voice = Voice(tables).formula("basmala").pause(0.6).talk(heard).hold(1.6).pause(0.3).verse(surah, 2)
    voice.pause(0.5).verse(36, 12)
    found, notes = opened(voice, voice.said)
    assert found.startswith(f"0:1:1-4 {surah}:1:1-1 {surah}:2:1-") and notes == noted
    (word,) = new(after(with_surahs_from_the_first_word, voice, voice.said), OPENING)
    assert word.end == pytest.approx(voice.said[4].start - 0.35, abs=0.1) and word.length > 1.5, "they are held"


@pytest.mark.parametrize("between", ["", "شكرا جزيلا لكم جميعا"], ids=["a hum", "an announcement"])
def test_but_something_like_them_is(tables: Tables, between: str) -> None:
    voice = Voice(tables).formula("basmala").pause(0.6).talk(between).hold(1.6).pause(0.3).verse(36, 2).verse(36, 3)
    assert opened(voice, voice.said)[0] == places(voice, voice.said)


# Words that stand too early


def squeezed(voice: Voice, first: int, seconds: float = 0.1) -> list[Word]:
    """The words of the voice, from this one on so many seconds each, one right after the other."""
    start = voice.said[first].start
    late = [
        Word(word.number, start + n * seconds, start + (n + 1) * seconds) for n, word in enumerate(voice.said[first:])
    ]
    return [*voice.said[:first], *late]


def test_words_go_where_their_sound_is(tables: Tables) -> None:
    voice = Voice(tables).verse(24, 4)
    found = after(with_early_words_later, voice, squeezed(voice, 6))
    assert at_the_times_of(found, voice.said)


def test_they_stay_when_the_sound_after_them_is_not_theirs(tables: Tables) -> None:
    voice = Voice(tables).verse(24, 4, 1, 6).talk("شكرا جزيلا لكم جميعا على حضوركم في هذا المكان")
    early = squeezed(voice, 3)
    assert at_the_times_of(after(with_early_words_later, voice, early), early, 0)


def test_and_when_less_than_three_seconds_are_unexplained(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 7)
    early = squeezed(voice, 4)
    assert at_the_times_of(after(with_early_words_later, voice, early), early, 0)


def test_the_other_models_say_where_they_are_if_the_main_one_cannot(tables: Tables) -> None:
    def say(voice: Voice, clear: float) -> Voice:
        return voice.verse(24, 4, 1, 16).hold(2.5).verse(24, 4, 17, clear=clear)

    dull, clear = heard_by(tables, say, 0.0, 0.95)
    late = [Word(word.number, 9.4 + n * 0.1, 9.5 + n * 0.1) for n, word in enumerate(dull.said[16:])]
    early = [*dull.said[:16], *late]
    by_third = Recording(tables, dull.heard, Answers(dull, third=clear), early, seed=1)
    found = with_early_words_later([replace(word) for word in early], by_third)
    assert at_the_times_of(found, clear.said)
    by_second = Recording(tables, dull.heard, Answers(dull, second=clear), early, seed=1, is_hard=True)
    *_, first, _, last = with_early_words_later([replace(word) for word in early], by_second)
    assert first.start < 11.9 and last.end > 13.5, "the main one says where, and the second one that they are there"


# Look-alikes between two runs of one surah


def taken_for(voice: Voice, first: int, last: int, other: tuple[int, int, int]) -> list[Word]:
    """The words of the voice, some of them with the numbers of another place."""
    number = voice.tables.quran.start[other[:2]] + other[2] - 1
    return [
        replace(word, number=number + n - first) if first <= n <= last else word for n, word in enumerate(voice.said)
    ]


def test_words_of_another_place_are_not_said_in_the_middle_of_a_verse(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12)
    found = after(without_look_alikes, voice, taken_for(voice, 4, 6, (2, 254, 3)))
    assert at_the_times_of(found, voice.said) and new(found, EXPECTED) == found[4:7]


@pytest.mark.parametrize(
    ("say", "count"),
    [
        (lambda voice: voice.verse(36, 12, 1, 4).verse(2, 254, 3, 5).verse(36, 12, 8, 13), 0),
        (lambda voice: voice.verse(36, 12, 1, 4).verse(36, 12, 2, 4).verse(36, 12, 8, 13), 0),
        (lambda voice: voice.verse(36, 12, 1, 2).verse(2, 254, 3, 5).verse(36, 12, 6, 13), 0),
    ],
    ids=["it is what is said", "words that were just said", "only two words before it"],
)
def test_what_is_really_said_stays(tables: Tables, say: Callable[[Voice], Voice], count: int) -> None:
    voice = say(Voice(tables))
    assert len(new(after(without_look_alikes, voice, voice.said), EXPECTED)) == count


def test_words_in_the_wrong_order_are_put_right(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12)
    six, seven = voice.said[5:7]
    turned = [*voice.said[:5], replace(six, number=seven.number), replace(seven, number=six.number), *voice.said[7:]]
    assert at_the_times_of(after(without_look_alikes, voice, turned), voice.said)


def test_what_a_pass_took_out_there_counts_as_said(tables: Tables) -> None:
    """One word is left of three that were misheard. Alone it is too short for the words that are expected."""
    voice = Voice(tables).verse(36, 12)
    words = taken_for(voice, 4, 7, (2, 254, 3))
    left, gone = [*words[:5], *words[8:]], words[5:8]
    assert new(after(without_look_alikes, voice, left), EXPECTED) == []
    recording = Recording(tables, voice.heard, Answers(voice), left, seed=1)
    recording.removed = [Removed(SPEECH, gone[0].start, gone[-1].end, [word.number for word in gone])]
    assert places(voice, without_look_alikes(left, recording)) == "36:12:1-14"
