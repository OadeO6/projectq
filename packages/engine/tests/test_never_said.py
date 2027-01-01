"""Words that nobody said, and words that stand where they cannot be."""

from collections.abc import Sequence
from dataclasses import replace

import pytest
from projectq_engine.listening.decoding.heard import Tables
from projectq_engine.listening.passes.joins import with_joins_read_again
from projectq_engine.listening.passes.never_said import without_what_was_never_said
from projectq_engine.listening.passes.recording import NEVER_SAID, Recording
from projectq_engine.listening.words import JOINS, REPEATED, STRAY, UNITS, Word, in_time
from voices import Answers, Said, Voice, after, as_said, at_the_times_of, new, places, there

NOTHING = "شكرا"
"""What the models that write words make of a sound in which none of the doubted words is."""


def squeezed(voice: Voice, first: int, count: int, start: float, each: float) -> list[Word]:
    """Words of the verse of the first one that was said, from this one on, each with so much time."""
    number = voice.tables.quran.start[voice.tables.quran.verse(voice.said[0].number)] + first - 1
    return [Word(number + n, start + n * each, start + (n + 1) * each) for n in range(count)]


def broken_off(tables: Tables) -> tuple[Voice, list[Word], list[Word]]:
    """He breaks off after six words and begins again. The words that he said, and three that the search put in."""
    voice = Voice(tables, unsaid=1e-5).verse(36, 12, 1, 6)
    start = voice.now
    voice.hold(0.8).pause(0.5).verse(36, 12)
    return voice, voice.said, squeezed(voice, 7, 3, start, 0.1)


def test_the_rest_of_a_verse_is_not_said_in_a_moment(tables: Tables) -> None:
    voice, said, more = broken_off(tables)
    words = in_time([*said, *more])
    recording = Recording(tables, voice.heard, Answers(voice, reads=NOTHING), words, seed=1)
    assert at_the_times_of(without_what_was_never_said(words, recording), said, 0)
    (removed,) = recording.removed
    assert removed.why == NEVER_SAID and removed.words == [word.number for word in more]


def test_words_that_were_read_there_stay(tables: Tables) -> None:
    voice, said, more = broken_off(tables)
    read = [replace(word, by=UNITS) for word in more]
    assert len(after(without_what_was_never_said, voice, in_time([*said, *read]), reads=NOTHING)) == len(said) + 3


def test_words_that_both_other_models_write_get_the_times_that_the_third_one_hears(tables: Tables) -> None:
    """The word after them was laid over their sound, because the main model does not hear them."""

    def say(clear: float) -> Voice:
        voice = Voice(tables, unsaid=1e-5).verse(24, 4, 1, 4).verse(24, 4, 5, 9, clear=clear)
        return voice.hold(3).verse(24, 4, 10)

    voice, third = say(0.0), say(0.95)
    start, end = voice.said[4].start, voice.said[9].end
    words = [*voice.said[:4], *squeezed(voice, 5, 5, start, 0.04), replace(voice.said[9], start=start + 0.2)]
    found = after(without_what_was_never_said, voice, [*words, *voice.said[10:]], third=third)
    assert [word.number for word in found] == [word.number for word in voice.said]
    assert [word.start for word in found[4:10]] == pytest.approx([w.start for w in voice.said[4:10]], abs=0.05)
    assert found[9].end == pytest.approx(end)


def test_or_a_part_of_the_time_by_their_letters(tables: Tables) -> None:
    """The third model is not asked where the main one writes letters all the time, here wrong ones."""
    voice = Voice(tables, unsaid=1e-5).verse(24, 4, 1, 4)
    start = voice.now
    voice.talk("شكرا جزيلا لكم جميعا على حضوركم").verse(24, 4, 10)
    end = voice.said[4].end
    words = [*voice.said[:4], *squeezed(voice, 5, 5, start, 0.04), replace(voice.said[4], start=start + 0.2)]
    written = " ".join(tables.quran.words[number] for number in tables.quran.numbers((24, 4))[:12])
    found = after(without_what_was_never_said, voice, [*words, *voice.said[5:]], reads=written)
    shared = found[4:10]
    assert [tables.quran.places[word.number].word for word in shared] == [5, 6, 7, 8, 9, 10]
    assert shared[0].start == pytest.approx(start) and shared[-1].end == pytest.approx(end)
    paces = [word.length / len(tables.writing.letters(word.number)) for word in shared]
    assert paces == pytest.approx([paces[0]] * 6, abs=0.001)


def test_the_word_beside_what_was_never_said_is_doubted_too(tables: Tables) -> None:
    voice, said, more = broken_off(tables)
    beside = squeezed(voice, 10, 1, more[-1].end, 0.25)
    alone = after(without_what_was_never_said, voice, in_time([*said, *beside]), reads=NOTHING)
    assert len(alone) == len(said) + 1, "nothing says that it is wrong"
    found = after(without_what_was_never_said, voice, in_time([*said, *more, *beside]), reads=NOTHING)
    assert at_the_times_of(found, said, 0)


@pytest.mark.parametrize(("reads", "stays"), [(NOTHING, False), ("", True)])
def test_no_word_is_in_a_silence_unless_it_is_written(tables: Tables, reads: str, stays: bool) -> None:
    voice = Voice(tables).verse(36, 12, 1, 4).pause(1.2).verse(36, 12, 6)
    in_silence = squeezed(voice, 5, 1, voice.said[3].end + 0.3, 0.5)
    words = in_time([*voice.said, *in_silence])
    text = reads or " ".join(tables.quran.words[word.number] for word in words)
    assert (len(after(without_what_was_never_said, voice, words, reads=text)) == len(words)) is stays


def test_a_held_note_is_one_word(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 4)
    voice.said[-1] = replace(voice.said[-1], end=voice.now + 0.7)
    start = voice.now + 0.7
    voice.sing(3).pause(0.6).verse(36, 13)
    inside = squeezed(voice, 5, 3, start, 0.7)
    found = after(without_what_was_never_said, voice, in_time([*voice.said, *inside]), reads=NOTHING)
    assert at_the_times_of(found, voice.said, 0)


def test_a_word_of_the_basmala_alone_is_none(tables: Tables) -> None:
    voice = Voice(tables).verse(1, 1, 2, 2).pause(4).verse(36, 12)
    assert places(voice, after(without_what_was_never_said, voice, voice.said)) == places(voice, voice.said[1:])
    whole = Voice(tables).verse(1, 1).pause(1).verse(1, 2)
    assert at_the_times_of(after(without_what_was_never_said, whole, whole.said), whole.said, 0)


def test_the_next_word_of_a_verse_takes_the_place_of_a_stray(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 6).verse(24, 4)
    stray = replace(voice.said[5], number=tables.quran.start[(2, 254)] + 6)
    words = [*voice.said[:5], stray, *voice.said[6:]]
    found = after(without_what_was_never_said, voice, words)
    assert at_the_times_of(found, voice.said, 0) and found[5].by == STRAY
    other = Voice(tables).verse(36, 12, 1, 5).verse(2, 254, 7, 7).verse(24, 4)
    assert at_the_times_of(after(without_what_was_never_said, other, other.said), other.said, 0), "it is said"


# Joins


def renumbered(voice: Voice, places_of: dict[int, tuple[int, int, int]]) -> list[Word]:
    start = voice.tables.quran.start
    return [
        replace(word, number=start[places_of[n][:2]] + places_of[n][2] - 1) if n in places_of else word
        for n, word in enumerate(voice.said)
    ]


@pytest.mark.parametrize(
    "wrong",
    [{5: (36, 12, 2)}, {5: (36, 12, 9)}, {4: (2, 254, 3), 5: (2, 254, 4)}],
    ids=["back", "on", "words of another surah"],
)
def test_the_words_of_a_verse_are_read_again_in_their_order(
    tables: Tables, wrong: dict[int, tuple[int, int, int]]
) -> None:
    voice = Voice(tables).verse(36, 12)
    found = after(with_joins_read_again, voice, renumbered(voice, wrong), reads=NOTHING)
    assert at_the_times_of(found, voice.said)
    assert [word.number for word in new(found, JOINS)] == [voice.said[n].number for n in wrong]


def test_words_that_were_leapt_over_are_not_put_in(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 5).verse(36, 12, 9)
    assert at_the_times_of(after(with_joins_read_again, voice, voice.said), voice.said, 0)
    found = after(with_joins_read_again, voice, renumbered(voice, {5: (36, 12, 6)}), reads=NOTHING)
    assert at_the_times_of(found, voice.said)


def test_what_is_said_again_stays(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 6).verse(36, 12, 3)
    assert at_the_times_of(after(with_joins_read_again, voice, voice.said), voice.said, 0)


@pytest.mark.parametrize(
    ("by", "reads", "stays"), [("search", "", True), ("search", NOTHING, False), (REPEATED, NOTHING, True)]
)
def test_a_word_that_others_speak_for_is_not_read_again(tables: Tables, by: str, reads: str, stays: bool) -> None:
    voice = Voice(tables).verse(36, 12)
    words = renumbered(voice, {5: (36, 12, 9)})
    words[5] = replace(words[5], by=by)
    text = reads or " ".join(tables.quran.words[word.number] for word in words)
    found = after(with_joins_read_again, voice, words, reads=text)
    assert (found[5].number == words[5].number) is stays


def test_a_long_part_is_not_read_again(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12)
    wrong: Sequence[Said] = [there(n, voice.now + n * 0.3, voice.now + n * 0.3 + 0.2) for n in range(1, 4)]
    apart = [replace(word, start=word.start + 20, end=word.end + 20) for word in as_said(tables, wrong)]
    words = [*voice.said, *apart]
    assert at_the_times_of(after(with_joins_read_again, voice.pause(25), words), words, 0)
