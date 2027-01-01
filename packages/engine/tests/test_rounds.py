"""The second round of listening, and what is done once after the last one."""

from dataclasses import replace

import pytest
from projectq_engine.listening import recited as module
from projectq_engine.listening.decoding.first import FirstWords
from projectq_engine.listening.decoding.heard import Tables
from projectq_engine.listening.failures import Failures
from projectq_engine.listening.named import named
from projectq_engine.listening.passes.fragments import without_unproven_fragments, without_words_in_formulas
from projectq_engine.listening.passes.given_back import with_time_given_back
from projectq_engine.listening.passes.order import END, FIRST, LAST
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.passes.stubs import without_lone_stubs
from projectq_engine.listening.recited import recited
from projectq_engine.listening.words import UNITS, Given, Word, as_passages
from projectq_engine.quran import Verse
from voices import Answers, Said, Voice, after, as_said, at_the_times_of, here, places, there

from tests.parity.quran import letters

# Which verses are in what no word explains


def spelled(tables: Tables, verse: Verse) -> str:
    return " ".join(letters(tables.quran.words[n]) for n in tables.quran.numbers(verse))


def verses_named(voice: Voice, known: list[Word], reads: str) -> tuple[set[Verse], int]:
    """And how often the reading model was asked."""
    asked = Answers(voice, reads=reads)
    recording = Recording(voice.tables, voice.heard, asked, known, seed=1)
    return named(as_passages(known, voice.tables.quran), recording), asked.times["reading"]


def test_the_reading_model_names_verses_where_no_word_is(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12).pause(1).talk("خشضظ خشضظ خشضظ خشضظ خشضظ خشضظ")
    found, times = verses_named(voice, voice.said, spelled(tables, (24, 4)))
    assert (24, 4) in found and times == 1
    assert verses_named(voice, voice.said, "شكرا جزيلا") == (set(), 1), "two words are no verse"
    assert verses_named(voice, voice.said, "") == (set(), 1)


def test_all_verses_are_named_that_share_the_phrase(tables: Tables) -> None:
    """Which of them it is, the search finds out."""
    voice = Voice(tables).talk("خشضظ خشضظ خشضظ خشضظ خشضظ خشضظ")
    found, _ = verses_named(voice, [], spelled(tables, (26, 8)))
    assert {(26, 8), (26, 103), (26, 121)} <= found


@pytest.mark.parametrize(
    ("talk", "held", "asked"),
    [("خشضظ خشضظ خشضظ خشض", 0, 0), ("خشضظ خشضظ خشضظ خشضظ خشضظ", 0, 1), ("", 6, 0), ("خشض", 2, 0)],
    ids=["shorter than two seconds", "longer", "without letters", "mostly without letters"],
)
def test_only_stretches_with_letters_are_asked_about(tables: Tables, talk: str, held: float, asked: int) -> None:
    voice = Voice(tables).verse(36, 12).pause(1).talk(talk).hold(held).pause(1)
    assert verses_named(voice, voice.said, "x")[1] == asked


def test_the_sound_between_the_words_of_a_passage_is_its_own(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 3).talk("خشضظ خشضظ خشضظ خشضظ خشضظ خشضظ").verse(36, 12, 4, 8)
    assert verses_named(voice, voice.said, "x")[1] == 0
    longer = Voice(tables).verse(36, 12, 1, 3).talk("خشضظ " * 13).verse(36, 12, 4, 8)
    assert verses_named(longer, longer.said, "x")[1] == 1, "after six seconds it is another passage"


@pytest.mark.parametrize(("verse", "rounds"), [(None, 1), ((36, 12), 1), ((24, 4), 2)])
def test_there_is_a_second_round_only_if_another_verse_is_named(
    tables: Tables, monkeypatch: pytest.MonkeyPatch, verse: Verse | None, rounds: int
) -> None:
    monkeypatch.setattr(module, "named", lambda *_: {verse} if verse else set())
    voice, steps, told = Voice(tables).verse(36, 12), list[str](), list[tuple[str, float | None]]()
    found, _ = recited(
        *(voice.sound, voice.numbers, Answers(voice), tables, Failures()),
        on_progress=lambda stage, part: told.append((stage, part)),
        watch=lambda step, _: steps.append(step),
    )
    assert [places(voice, passage.words) for passage in found] == [places(voice, voice.said)]
    first, last, end = ([one.__name__ for one in some] for some in (FIRST, LAST, END))
    held = "outside_pauses"
    assert steps == [*(["first_words", *first, held] * rounds), *last, held, *end]
    assert told.count(("decode_repair", None)) == rounds == told.count(("decode_repair", 0.0))
    of_last = [part for _, part in told[-len(steps) // rounds :] if part is not None]
    assert of_last == sorted(of_last) and told[-1] == ("decode_repair", 1.0)


def test_in_the_second_round_the_words_are_looked_for_among_the_named_verses_too(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12)
    first_words = FirstWords(voice.heard, Answers(voice), tables, Failures())
    first = first_words.found()
    again = first_words.found({(24, 4)})
    assert (24, 4) not in first.verses and {(24, 3), (24, 4), (24, 5)} <= again.verses
    assert first.verses < again.verses and first.of_one == again.of_one != ()
    assert at_the_times_of(again.words, first.words, 0)


def test_the_clearer_copy_is_made_once(tables: Tables, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("projectq_engine.listening.decoding.first.enhanced", lambda sound: sound)
    voice, clear = (Voice(tables).verse(36, 12) for _ in range(2))
    for ayah in range(13, 18):
        voice.pause(0.5).verse(36, ayah, clear=0)
        clear.pause(0.5).verse(36, ayah)
    asked = Answers(voice, copy=clear)
    first_words = FirstWords(voice.heard, asked, tables, Failures())
    first, again = first_words.found(), first_words.found({(24, 4)})
    assert first.is_hard and again.is_hard and asked.times["copy"] == 1
    assert places(voice, first.words) == places(voice, again.words) == places(voice, voice.said)


def test_what_was_read_in_the_first_round_is_not_read_again(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12)
    asked = Answers(voice)
    recording = Recording(tables, voice.heard, asked, voice.said, seed=1)
    first_words = FirstWords(voice.heard, asked, tables, Failures())
    recording.readings.of_part(0, 2)
    again = recording.after(first_words.found())
    again.readings.of_part(0, 2)
    assert asked.times["reading"] == 1 and again.surah == 36 and not again.is_hard and recording.surah is None


# time that is given back


def given(tables: Tables, *more: Word) -> tuple[Word, Word, Word]:
    """A word that gave 0.3 s to the one before it and 0.2 s to the one after it."""
    (before, word, behind) = as_said(tables, [here(3, 1, 1.3), here(4, 1.3, 1.8), here(5, 1.8, 2)])
    first, second = Given((1.0, 1.8), (1.3, 1.8), True), Given((1.3, 2.0), (1.3, 1.8), False)
    word.gave = first, second
    return replace(before, by=UNITS, took=first), word, replace(behind, by=UNITS, took=second)


@pytest.mark.parametrize(
    ("left", "beside", "starts", "ends"),
    [
        ((0, 2), [], 1.3, 1.8),  # both words are still there
        ((), [], 1.0, 2.0),
        ((0,), [], 1.3, 2.0),
        ((2,), [], 1.0, 1.8),
        ((), [there(3, 0.5, 1.1)], 1.1, 2.0),  # only as far as there is room
        ((), [there(3, 1.9, 2.5)], 1.0, 1.9),
        ((), [there(3, 0.5, 1.5)], 1.0, 2.0),  # one that lies over it is no neighbour
    ],
)
def test_a_word_gets_its_time_back_when_the_new_ones_are_gone(
    tables: Tables, left: tuple[int, ...], beside: list[Said], starts: float, ends: float
) -> None:
    before, word, behind = given(tables)
    words = [w for n, w in ((0, before), (1, word), (2, behind)) if n == 1 or n in left] + as_said(tables, beside)
    found = after(with_time_given_back, Voice(tables).hold(3), words)
    (same,) = [w for w in found if w.number == word.number]
    assert (same.start, same.end) == (starts, ends) and same.gave == ()


def test_a_word_that_was_moved_since_keeps_its_time(tables: Tables) -> None:
    _, word, _ = given(tables)
    word.start, word.end = 1.31, 1.79
    (found,) = after(with_time_given_back, Voice(tables).hold(3), [word])
    assert (found.start, found.end) == (1.31, 1.79)


@pytest.mark.parametrize(("at_start", "starts", "ends"), [(True, 1.98, 2.04), (False, 2.0, 2.06)])
def test_a_short_word_gets_room_on_the_side_of_the_new_ones(
    tables: Tables, at_start: bool, starts: float, ends: float
) -> None:
    """Also when it had given them nothing, because there was room beside it."""
    (word,) = as_said(tables, [here(4, 2.0, 2.04)])
    word.gave = (Given((2.0, 2.04), (2.0, 2.04), at_start),)
    (found,) = after(with_time_given_back, Voice(tables).hold(3), [word])
    assert (found.start, found.end) == pytest.approx((starts, ends))


# fragments


def test_a_fragment_that_is_heard_stays(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12).pause(1).verse(24, 4, 3, 6).pause(1).verse(36, 13)
    assert len(after(without_unproven_fragments, voice, voice.said)) == len(voice.said)


FRAGMENTS: dict[str, tuple[int, int, float, Verse | None, bool]] = {
    # The first and the last word of 24:4, seconds from its end to the end of the recording, a verse that is also said
    "alone": (3, 6, 3, None, False),
    "one word": (3, 3, 3, None, False),
    "six words": (3, 8, 3, None, True),
    "cut by the end of the recording": (3, 6, 1, None, True),
    "its verse goes on in the next one": (3, 6, 3, (24, 5), True),
    "the same surah, but further away": (3, 6, 3, (24, 6), False),
}


@pytest.mark.parametrize("name", FRAGMENTS)
def test_a_fragment_that_nobody_hears_goes_if_it_stands_alone(tables: Tables, name: str) -> None:
    first, last, then, beside, stays = FRAGMENTS[name]
    voice = Voice(tables).verse(36, 12)
    if beside:
        voice.pause(1).verse(*beside)
    voice.pause(1)
    start = voice.now
    voice.talk("شكرا جزيلا لكم جميعا على حضوركم").pause(then)
    each = (voice.now - then - start) / (last - first + 1)
    number = tables.quran.start[(24, 4)] + first - 1
    fragment = [Word(number + n, start + n * each, start + (n + 1) * each) for n in range(last - first + 1)]
    found = after(without_unproven_fragments, voice, [*voice.said, *fragment])
    assert (len(found) == len(voice.said) + len(fragment)) is stays and len(found) >= len(voice.said)


def test_a_whole_verse_needs_no_proof(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12).pause(1).talk("شكرا جزيلا لكم جميعا").pause(3)
    start = voice.said[-1].end + 1
    whole = [Word(n, start + m, start + m + 0.9) for m, n in enumerate(tables.quran.numbers((112, 2)))]
    assert len(after(without_unproven_fragments, voice, [*voice.said, *whole])) == len(voice.said) + len(whole)


def test_every_word_of_a_fragment_must_be_heard(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12).pause(1).verse(24, 4, 3, 5).pause(3)
    wrong = Word(tables.quran.start[(24, 4)] + 5, voice.said[-1].end, voice.said[-1].end + 0.1)
    found = after(without_unproven_fragments, voice, [*voice.said, wrong])
    assert places(voice, found) == places(voice, voice.said[:-3])


def test_a_word_in_a_formula_is_misheard(tables: Tables) -> None:
    voice = Voice(tables).formula("basmala").pause(0.6).verse(36, 2)
    second = voice.said[1]
    (inside, beside) = as_said(tables, [there(3, second.start, second.end), there(3, second.start - 1, second.start)])
    found = after(without_words_in_formulas, voice, [*voice.said, inside])
    assert at_the_times_of(found, voice.said, 0)
    assert len(after(without_words_in_formulas, voice, [*voice.said, beside])) == len(voice.said) + 1


def test_a_phrase_is_placed_again_by_the_words_that_are_left(tables: Tables) -> None:
    voice = Voice(tables).verse(2, 267, 1, 5)
    first = tables.quran.start[(2, 254)]
    given = [replace(word, number=first + n) if n < 4 else word for n, word in enumerate(voice.said)]
    assert places(voice, after(without_words_in_formulas, voice, given)) == "2:267:1-5"


# what is shown


@pytest.mark.parametrize(
    ("words", "left"),
    [
        ([there(3, 1, 1.1)], 0),
        ([there(3, 1, 1.4)], 1),
        ([there(3, 1, 1.1), there(4, 1.2, 1.3)], 2),
        ([here(6, 1, 1.19)], 0),  # two letters, but shorter than any word that is said alone
        ([here(6, 1, 1.21)], 1),
        ([((0, 1, 1), 1, 1.1)], 1),  # of a formula
    ],
)
def test_a_stub_that_is_a_passage_by_itself_is_not_shown(tables: Tables, words: list[Said], left: int) -> None:
    voice = Voice(tables).hold(3)
    recording = Recording(tables, voice.heard, Answers(voice), [], seed=1)
    number = {**tables.quran.start, (0, 1): tables.quran.formulas["basmala"][0]}
    said = [Word(number[place[:2]] + place[2] - 1, start, end) for place, start, end in words]
    assert sum(len(p.words) for p in without_lone_stubs(as_passages(said, tables.quran), recording)) == left
