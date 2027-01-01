"""Whole verses that the main model writes, and nobody found."""

import pytest
from projectq_engine.listening.decoding.heard import Tables
from projectq_engine.listening.models import ROW
from projectq_engine.listening.passes import retrieved as module
from projectq_engine.listening.passes.quoted import with_quoted_verses
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.passes.retrieved import retrieved
from projectq_engine.listening.words import QUOTED, Word
from projectq_engine.listening.writing import read
from voices import Answers, Voice, after, at_the_times_of, new, places, without

TALK = "شكرا جزيلا لكم جميعا"


def quoted(voice: Voice, words: list[Word]) -> str:
    return places(voice, new(after(with_quoted_verses, voice, words), QUOTED))


def without_formulas(voice: Voice, words: list[Word]) -> str:
    """The same, if the search for formulas had found none. It takes 1:3 for a part of the basmala."""
    recording = Recording(voice.tables, voice.heard, Answers(voice), words, seed=1)
    recording.beside_formulas = recording.numbers
    return places(voice, new(with_quoted_verses([*words], recording), QUOTED))


def test_a_verse_in_a_talk_is_found_whole(tables: Tables) -> None:
    voice = Voice(tables).talk(TALK).pause(0.6).verse(112, 3).pause(0.6).talk(TALK)
    found = after(with_quoted_verses, voice, [])
    assert at_the_times_of(found, voice.said) and {word.by for word in found} == {QUOTED}


@pytest.mark.parametrize("pause", [0.4, 1.1])
def test_it_may_be_said_in_three_parts(tables: Tables, pause: float) -> None:
    voice = Voice(tables).talk(TALK).pause(2)
    voice.verse(24, 4, 1, 4).pause(pause).verse(24, 4, 5, 8).pause(pause).verse(24, 4, 9)
    assert quoted(voice, []) == places(voice, voice.said)


def test_but_not_with_long_pauses(tables: Tables) -> None:
    voice = Voice(tables).verse(112, 3, 1, 2).pause(1.3).verse(112, 3, 3)
    assert quoted(voice, []) == ""


@pytest.mark.parametrize(
    ("verse", "parts"), [((112, 3), [(1, 1), (3, 4)]), ((112, 2), [(1, 2)])], ids=["a word is missing", "too short"]
)
def test_what_is_no_whole_verse_is_left(tables: Tables, verse: tuple[int, int], parts: list[tuple[int, int]]) -> None:
    voice = Voice(tables).talk(TALK).pause(0.6)
    for first, last in parts:
        voice.verse(*verse, first, last)
    assert quoted(voice.pause(0.6).talk(TALK), []) == ""


def test_the_little_that_was_found_there_goes(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12).pause(1.5).verse(24, 4).pause(1.5).verse(36, 13)
    first, last = len(tables.quran.numbers((36, 12))), len(voice.said) - len(tables.quran.numbers((36, 13)))
    others = [*voice.said[:first], *voice.said[last:]]
    part = [
        Word(tables.quran.start[(2, 255)] + n, word.start, word.end) for n, word in enumerate(voice.said[first:][:3])
    ]
    found = after(with_quoted_verses, voice, [*others, *part])
    assert places(voice, found) == places(voice, voice.said)
    half = voice.said[first : first + 10]
    assert quoted(voice, [*others, *half]) == "", "too much of it has words"


@pytest.mark.parametrize(("part", "found"), [(0.3, "112:3:1-4"), (0.5, "")])
def test_a_long_word_may_cover_too_much_of_it(tables: Tables, part: float, found: str) -> None:
    """It begins a little before the verse, and so before the sound in which words are counted."""
    voice = Voice(tables).verse(112, 1).pause(1.5).verse(112, 3).pause(0.6)
    begins, end = voice.said[4].start, voice.said[-1].end
    held = Word(voice.said[0].number, begins - 0.2, begins + part * (end - begins))
    assert quoted(voice, [*voice.said[:4], held]) == found


def test_the_sound_of_a_word_that_reaches_into_it_stays_its_own(tables: Tables) -> None:
    """And without the time for its first words the verse is not there as a whole."""
    voice = Voice(tables).verse(112, 1).pause(1.5).verse(112, 3).pause(0.6)
    begins, end = voice.said[4].start, voice.said[4].start + 0.3 * (voice.said[-1].end - voice.said[4].start)
    for since, found in ((begins - 0.2, "112:3:1-4"), (begins - 1.0, "")):
        assert quoted(voice, [*voice.said[:4], Word(voice.said[0].number, since, end)]) == found


def test_a_word_that_was_misheard_in_it_goes(tables: Tables) -> None:
    voice = Voice(tables).verse(112, 3)
    assert quoted(voice, [Word(tables.quran.start[(36, 2)], 0.5, 0.8)]) == places(voice, voice.said)


@pytest.mark.parametrize(("before", "after_it"), [((26, 8), None), ((26, 103), None), (None, (26, 123))])
def test_of_verses_with_one_text_it_is_the_one_that_goes_on(
    tables: Tables, before: tuple[int, int] | None, after_it: tuple[int, int] | None
) -> None:
    """The words around it are not heard clearly. Otherwise the letters would show one long passage."""
    voice = Voice(tables)
    if before:
        voice.verse(*before, clear=0.0).pause(1.5)
    first = len(voice.said)
    surah, ayah = (before[0], before[1] + 1) if before else (26, 122)
    voice.verse(surah, ayah)
    last = len(voice.said)
    if after_it:
        voice.pause(1.5).verse(*after_it, clear=0.0)
    words = [*voice.said[:first], *voice.said[last:]]
    assert quoted(voice, words) == places(voice, voice.said[first:last])


def test_what_is_said_again_is_not_another_verse(tables: Tables) -> None:
    voice = Voice(tables).verse(112, 3).pause(1.5).verse(112, 3)
    assert quoted(voice, voice.said[:4]) == ""
    later = Voice(tables).verse(112, 3).pause(1.5).hold(30).pause(1.5).verse(112, 3)
    assert quoted(later, later.said[:4]) == "112:3:1-4"


def test_nor_the_end_of_the_verse_before(tables: Tables) -> None:
    """1:1 ends with all words of 1:3."""
    voice = Voice(tables).verse(1, 1, 1, 2).pause(1.5).verse(1, 1, 3, 4).hold(0.3)
    assert without_formulas(voice, voice.said[:2]) == ""
    alone = Voice(tables).verse(36, 12).pause(1.5).verse(1, 3).hold(0.3)
    assert without_formulas(alone, without(alone, -2, -1)) == "1:3:1-2"


@pytest.mark.parametrize(("then", "found"), [((1, 2), "1:1:1-4"), ((112, 1), "0:1:1-4")])
def test_the_basmala_is_a_verse_only_in_the_first_surah(tables: Tables, then: tuple[int, int], found: str) -> None:
    voice = Voice(tables).verse(1, 1).pause(1.5).verse(*then)
    words = voice.said[4:]
    assert without_formulas(voice, words) == found


def test_what_is_a_part_of_more_is_left_to_a_later_step(tables: Tables) -> None:
    voice = Voice(tables).talk(TALK).pause(1.5).verse(112, 3).pause(1.5).verse(112, 4, 1, 3).pause(1.5).talk(TALK)
    assert quoted(voice, []) == ""


# passages that the letters show


def test_a_text_that_is_too_long_is_cut_at_its_longest_pause(tables: Tables, monkeypatch: pytest.MonkeyPatch) -> None:
    voice = Voice(tables).verse(36, 12).pause(0.5).verse(36, 13).pause(2).verse(36, 14).pause(0.5).verse(36, 15)
    recording = Recording(tables, voice.heard, Answers(voice), [], seed=1)
    text = read(recording.beside_formulas, tables.writing)
    whole = retrieved(text, recording)
    assert [(p.first, p.last) for p in whole] == [(voice.said[0].number, voice.said[-1].number)]
    monkeypatch.setattr(module, "_LARGEST", module.size_of(whole[0], text, recording) - 1)
    halves = retrieved(text, recording)
    assert [p.first for p in halves] == [tables.quran.start[(36, 12)], tables.quran.start[(36, 14)]]
    assert text[halves[1].first_written].first * ROW > text[halves[0].last_written].end * ROW + 1.9
    monkeypatch.setattr(module, "_LARGEST", 1)
    parts = retrieved(text, recording)
    assert parts and all(p.last_written - p.first_written < 3 for p in parts), "three words are not cut again"
