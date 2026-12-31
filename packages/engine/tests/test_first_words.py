"""The first words, of a made-up voice. That real recordings give engine1-fork's words is shown by `python -m
tests.parity steps` (docs/engine.md)."""

import json
from collections.abc import Iterable
from itertools import pairwise
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from projectq_engine.failure import EngineError
from projectq_engine.listening.decoding.again import added
from projectq_engine.listening.decoding.first import First, FirstWords
from projectq_engine.listening.decoding.heard import Heard, Tables
from projectq_engine.listening.decoding.labels import place_phrases, place_verses, place_words
from projectq_engine.listening.decoding.retrieval import consonants
from projectq_engine.listening.decoding.search import Said, Stretch, _needed, _with_needed
from projectq_engine.listening.decoding.stretches import passages
from projectq_engine.listening.decoding.times import not_held_too_long, outside_pauses
from projectq_engine.listening.failures import Failures
from projectq_engine.listening.likelihood.evidence import ENOUGH_LETTERS, Evidence
from projectq_engine.listening.likelihood.fit import Fit
from projectq_engine.listening.models import Numbers
from projectq_engine.listening.models.together import Models
from projectq_engine.listening.sound import Samples
from projectq_engine.listening.words import Passage, Word, one_after_the_other
from projectq_engine.listening.writing import Writing, read
from projectq_engine.quran import Verse
from voices import Answers, Voice, places


def found(voice: Voice, second: Voice | None = None, copy: Voice | None = None) -> list[Word]:
    """second: as the second model hears it, if not in the same way. copy: a clearer copy, if one may be made."""
    return first(voice, Answers(voice, second, copy), Failures()).words


def first(voice: Voice, asked: Any, failures: Failures) -> First:
    return FirstWords(voice.heard, asked, voice.tables, failures).found()


@pytest.mark.parametrize("last", [13, 14], ids=["as many in all", "one more in all"])
def test_a_spelling_that_divides_words_otherwise_is_refused(tables: Tables, folder: Path, last: int) -> None:
    """Every word after the first difference would have the letters of another one."""
    spelling = json.loads((folder / "spelling.json").read_text(encoding="utf-8"))
    spelling["36:1"].append("و")
    spelling["36:12"] = spelling["36:12"][:last]
    (folder / "other.json").write_text(json.dumps(spelling), encoding="utf-8")
    with pytest.raises(ValueError, match=r"other.json: 36:1 has 2 words, and 1 here"):
        Writing(tables.quran, folder / "symbols.json", folder / "other.json")


def test_what_is_recited_is_found_with_its_times(tables: Tables) -> None:
    voice = Voice(tables).pause(1).verse(36, 1).pause(0.5).verse(36, 2).pause(0.6).verse(36, 3)
    words = found(voice)
    assert places(voice, words) == "36:1:1-1 36:2:1-2 36:3:1-3"
    assert words[0].start == pytest.approx(1.0, abs=0.03) and {word.by for word in words} == {"search"}
    assert all(a.end <= b.start for a, b in zip(words, words[1:], strict=False))


def test_a_long_recitation_is_followed_from_its_beginning(tables: Tables) -> None:
    """The search lets go of ways every ten seconds, and must keep those that lead back to the first word."""
    voice = Voice(tables)
    for ayah in range(1, 13):
        voice.verse(36, ayah).pause(0.6)
    assert voice.now > 35
    assert [word.number for word in found(voice)] == [word.number for word in voice.said]


def test_the_way_back_needs_only_the_ways_that_are_kept() -> None:
    """From every way of the last row, and from outside, through 60 rows of ways that are made up at random."""
    random = np.random.default_rng(3)
    rows, states, at_once = 60, 12, 7
    ways = [np.sort(random.choice(states, random.integers(1, 9), replace=False)) for _ in range(rows)]
    outside_came = np.array([-1, *(random.choice([-1, *before]) for before in ways[:-1])], np.int32)
    came = [np.full(len(ways[0]), -1), *(random.choice([-1, *b], len(w)) for b, w in pairwise(ways))]

    kept = np.empty(1, np.int32), np.empty(1, np.int32)
    begins, asked = np.zeros(rows + 1, np.int64), np.full(states, -1, np.int32)
    for first in range(0, rows, at_once):
        last = range(first, min(rows, first + at_once))
        late, late_came = (np.concatenate([of[row] for row in last]).astype(np.int32) for of in (ways, came))
        starts = np.cumsum([0, *(len(ways[row]) for row in last)])
        needed = _needed(late, late_came, starts, len(last), outside_came, first, asked)
        kept = _with_needed(kept[0], kept[1], begins, first, late, late_came, starts, len(last), needed)

    assert begins[-1] < sum(map(len, ways)) * 0.8, "or nothing was let go"
    for state in (-1, *ways[-1]):
        for row in range(rows - 1, -1, -1):
            if state == -1:
                state = outside_came[row]
                continue
            there = kept[0][begins[row] : begins[row + 1]].tolist()
            before = kept[1][begins[row] + there.index(state)]
            assert before == came[row][ways[row].tolist().index(state)]
            state = before


def test_silence_and_talk_have_no_words(tables: Tables) -> None:
    assert found(Voice(tables).pause(5)) == []
    assert found(Voice(tables).talk("مرحبا بكم في هذا البرنامج الجديد عن الطبخ").pause(1)) == []


def test_a_reciter_goes_back_after_a_breath_and_jumps_to_another_surah(tables: Tables) -> None:
    voice = Voice(tables).verse(24, 4, 1, 8).pause(0.6).verse(24, 4, 6).pause(0.8)
    voice.verse(112, 1).pause(0.5).verse(112, 2).pause(0.5).verse(112, 3).pause(0.5).verse(112, 4)
    assert places(voice, found(voice)).startswith("24:4:1-8 24:4:6-")
    assert places(voice, found(voice)).endswith("112:1:1-4 112:2:1-2 112:3:1-4 112:4:1-5")


def test_no_word_goes_on_through_a_pause(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 20)
    end = voice.now
    voice.pause(2).verse(36, 21)
    for word in found(voice):
        assert word.end <= end + 0.05 or word.start >= end + 1.95


def test_a_word_of_a_formula_is_not_near_the_last_surah(tables: Tables) -> None:
    """Though its number is the next one."""
    last = tables.quran.count - 1
    surah = Stretch([Said(last - 4 + n, 20 * n, 20 * n + 15) for n in range(5)], 0, 95)
    word = Stretch([Said(last + 1, 120, 130)], 120, 130)
    (passage,) = passages([surah, word], Voice(tables).hold(3).flow, tables.quran)
    assert [word.number for word in passage.words] == [*range(last - 4, last + 1)]


@pytest.mark.parametrize(
    ("number", "start", "end", "becomes"),
    [
        (1, 1.0, 1.5, (1.0, 1.5)),
        (1, 1.0, 2.6, (1.0, 2.0)),  # it goes on into the pause
        (1, 2.4, 4.0, (3.0, 4.0)),  # it begins in the pause
    ],
)
def test_the_times_of_a_word_end_at_a_pause(
    tables: Tables, number: int, start: float, end: float, becomes: tuple[float, float]
) -> None:
    flow = Voice(tables).hold(2).pause(1).hold(2).flow
    (word,) = outside_pauses([Word(number, start, end)], flow, tables.quran)
    assert (word.start, word.end) == pytest.approx(becomes, abs=0.03)


def test_a_verse_does_not_begin_in_the_last_breath_of_the_one_before(tables: Tables) -> None:
    flow = Voice(tables).hold(2).pause(1).hold(2).flow
    first = tables.quran.start[(36, 21)]
    words = [Word(first - 1, 0.5, 1.7), Word(first, 1.8, 2.0), Word(first + 1, 3.5, 4.0)]
    assert [round(w.start, 1) for w in outside_pauses(words, flow, tables.quran)] == [0.5, 3.0, 3.5]
    later = [words[0], Word(first + 1, 1.8, 2.0), Word(first + 2, 3.5, 4.0)]  # not the first word of a verse
    assert [round(w.start, 1) for w in outside_pauses(later, flow, tables.quran)] == [0.5, 1.8, 3.5]


def test_a_verse_that_begins_after_a_breath_begins_there(tables: Tables) -> None:
    flow = Voice(tables).hold(1.4).pause(0.2).hold(0.4).pause(1).hold(2).flow
    first = tables.quran.start[(36, 21)]
    words = [Word(first - 1, 0.5, 1.35), Word(first, 1.65, 2.0), Word(first + 1, 3.5, 4.0)]
    assert [w.start for w in outside_pauses(words, flow, tables.quran)] == [0.5, 1.65, 3.5]


def test_a_word_is_held_only_so_long(tables: Tables) -> None:
    """What sounds after that may be other words, and later passes look for them."""
    quran, writing = tables.quran, tables.writing
    short, long = quran.start[(112, 1)], quran.start[(36, 13)]  # two letters, and six
    words = [Word(short, 0, 9), Word(long, 10, 19), Word(long, 20, 21), Word(quran.formulas["basmala"][0], 22, 30)]
    lengths = [word.length for word in not_held_too_long(words, quran, writing)]
    assert lengths == pytest.approx([2.5, 1 + 0.3 * len(writing.letters(long)), 1, 8])


def test_formulas_are_found_by_name_and_do_not_hide_what_follows(tables: Tables) -> None:
    voice = Voice(tables).formula("istiadha").pause(1).formula("basmala").pause(1).verse(112, 1).verse(112, 2)
    words = found(voice)
    assert places(voice, words) == "-1:1:1-5 0:1:1-4 112:1:1-4 112:2:1-2"
    assert [word.by for word in words[:9]] == ["istiadha"] * 5 + ["basmala"] * 4


def test_a_formula_that_is_written_in_one_word_with_the_verse_does_not_hide_it(tables: Tables) -> None:
    voice = Voice(tables).formula("basmala")
    voice.symbols[-5] = 0  # the gap after its last word is not heard
    voice.pause(1).verse(112, 1).verse(112, 2)
    assert places(voice, found(voice)) == "0:1:1-4 112:1:1-4 112:2:1-2"


def test_the_verse_that_holds_the_istiadha_is_looked_for_only_where_it_is_recited(tables: Tables) -> None:
    voice = Voice(tables).verse(16, 97).pause(0.6).verse(16, 98).pause(0.6).verse(16, 99)
    # Its end is found as the formula too. A later pass takes that away.
    assert {*tables.quran.numbers((16, 98))} < {word.number for word in found(voice)}
    formula = consonants(read(Voice(tables).formula("istiadha").numbers, tables.writing))
    assert (16, 97) not in tables.candidates.of([], formula, formulas=[])
    text = read(Voice(tables).verse(16, 98).numbers, tables.writing)
    assert (16, 98) in tables.candidates.of(text, consonants(text), formulas=[])
    voice = Voice(tables).formula("istiadha").pause(1).verse(36, 1).pause(0.5).verse(36, 2).verse(36, 3).verse(36, 4)
    assert (16, 98) not in Heard(tables, voice.sound, voice.numbers, voice.flow).verses()
    assert "16:98" not in places(voice, found(voice))


def test_of_two_places_with_the_same_words_the_neighbours_say_which(tables: Tables) -> None:
    """24:5 and 3:89 are the same."""
    for surah, first in ((24, 4), (3, 88)):
        voice = Voice(tables).verse(surah, first).pause(0.6).verse(surah, first + 1).pause(0.6).verse(surah, first + 2)
        verses = [(surah, first + n) for n in range(3)]
        assert places(voice, found(voice)) == " ".join(f"{s}:{a}:1-{tables.quran.length[(s, a)]}" for s, a in verses)


def test_a_phrase_that_begins_two_verses_belongs_to_the_one_that_goes_on(tables: Tables) -> None:
    """2:254 and 2:267 begin with the same four words."""
    for ayah in (254, 267):
        voice = Voice(tables).verse(2, ayah)
        length = tables.quran.length[(2, ayah)]
        assert places(voice, found(voice)) == f"2:{ayah}:1-{length}"


def said(tables: Tables, *verses: tuple[int, int]) -> list[Word]:
    """The words of these verses, one a second."""
    numbers = [number for verse in verses for number in tables.quran.numbers(verse)]
    return [Word(number, n, n + 0.9) for n, number in enumerate(numbers)]


def verses(tables: Tables, words: list[Word]) -> list[tuple[int, int]]:
    return list(dict.fromkeys(tables.quran.verse(word.number) for word in words))


@pytest.mark.parametrize(
    ("recited", "are"),
    [
        ([(24, 4), (3, 89), (24, 6)], [(24, 4), (24, 5), (24, 6)]),
        ([(24, 4), (3, 89)], [(24, 4), (24, 5)]),
        ([(3, 88), (3, 89), (24, 6)], [(3, 88), (3, 89), (24, 6)]),  # it has a neighbour where it is
        ([(36, 1), (3, 89), (36, 2)], [(36, 1), (3, 89), (36, 2)]),  # nobody knows
        ([(26, 102), (26, 8), (26, 123)], [(26, 102), (26, 103), (26, 123)]),
        ([(26, 104), (26, 8), (26, 120)], [(26, 9), (26, 8), (26, 120)]),  # 26:103 or 26:121? It stays
        ([(26, 102), (26, 8), (26, 9), (26, 105)], [(26, n) for n in range(102, 106)]),  # two verses in a row
        ([(26, 7), (26, 8), (26, 9), (26, 105)], [(26, 7), (26, 8), (26, 9), (26, 105)]),
    ],
)
def test_a_verse_with_twins_is_the_one_beside_its_neighbour(
    tables: Tables, recited: list[tuple[int, int]], are: list[tuple[int, int]]
) -> None:
    words = said(tables, *recited)
    place_verses(words, tables.quran)
    assert verses(tables, words) == are


def test_the_places_are_found_in_a_recitation_of_several_surahs_too(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12).pause(1).verse(35, 5).pause(1)
    voice.verse(24, 4).pause(1).talk("مرحبا بكم").pause(1).verse(24, 5).pause(1).talk("مرحبا").pause(1)
    voice.verse(2, 267, 1, 4).pause(0.5).talk("خشضظ ثغخش ضظثغ خشضظ ثغ").pause(0.5).verse(2, 267, 5)
    voice.pause(1).verse(101, 2, 2).pause(0.5).talk("خشضظ ثغخش ضظثغ خشضظ ثغ").pause(0.5).verse(101, 3)
    assert {(24, 4), (24, 5), (2, 267)} < {*verses(tables, found(voice))}
    assert "101:2:2-2 101:3:1-4" in places(voice, found(voice))
    assert not {(3, 89), (2, 254)} & {*verses(tables, found(voice))}


def test_a_word_that_stands_alone_is_the_one_that_leads_on(tables: Tables) -> None:
    """101:1 is the second word of 101:2 too."""
    first = tables.quran.start[(101, 1)]
    words = [Word(first + 2, 0, 1), Word(first + 1, 2, 3)]
    place_words(words, tables.quran, tables.writing)
    assert [word.number for word in words] == [first, first + 1]


def test_a_phrase_that_leads_to_a_word_of_another_verse_is_of_that_verse(tables: Tables) -> None:
    one, other = tables.quran.start[(2, 254)], tables.quran.start[(2, 267)]
    words = [Word(number, n, n + 0.9) for n, number in enumerate((*range(one, one + 4), other + 4))]
    place_phrases(words, tables.quran, tables.writing)
    assert [word.number for word in words] == [*range(other, other + 5)]


def test_three_words_are_believed_only_near_others(tables: Tables) -> None:
    lost = Voice(tables).verse(35, 1).pause(9).verse(24, 6, 1, 3)
    assert "24:6" not in places(lost, found(lost))
    near = Voice(tables).verse(35, 1).pause(1).talk("مرحبا بكم").pause(1).verse(35, 2, 1, 3)
    assert places(near, found(near)).endswith("35:2:1-3")


def test_the_second_model_is_asked_for_a_verse_that_the_main_one_hardly_hears(tables: Tables) -> None:
    def recitation(clear: float) -> Voice:
        voice = Voice(tables).verse(36, 12).pause(1).verse(36, 13).pause(1).verse(36, 14, clear=clear).pause(1)
        return voice.verse(36, 15).pause(1).verse(36, 16)

    dull, sharp = recitation(0), recitation(0.9)
    whole = f"36:14:1-{tables.quran.length[(36, 14)]}"
    assert whole not in places(dull, found(dull)) and whole in places(dull, found(dull, second=sharp))


def test_a_clearer_copy_is_heard_when_much_was_not_understood(tables: Tables, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("projectq_engine.listening.decoding.first.enhanced", lambda sound: sound)  # it takes seconds

    def recitation(clear: float) -> Voice:
        voice = Voice(tables).verse(36, 12)
        for ayah in range(13, 18):
            voice.pause(0.5).verse(36, ayah, clear=clear)
        return voice

    dull, sharp = recitation(0), recitation(0.9)
    assert places(dull, found(dull, copy=dull)) == f"36:12:1-{tables.quran.length[(36, 12)]}"
    assert places(dull, found(dull, copy=sharp)).endswith(f"36:17:1-{tables.quran.length[(36, 17)]}")


def test_the_second_model_hears_a_recording_once_however_often_it_is_asked(
    tables: Tables, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("projectq_engine.listening.decoding.first.enhanced", lambda sound: sound)
    voice = Voice(tables).verse(36, 12)
    for ayah in (13, 15, 17):  # each of them is asked about by itself
        voice.pause(1).verse(36, ayah, clear=0).pause(1).verse(36, ayah + 1)
    heard = []

    class Second:
        def hear(self, sound: Samples, rows: int) -> Numbers:
            heard.append(rows)
            return voice.numbers

    asked: Any = Models(voice.sound, len(voice.numbers), None, Second(), None, None)  # type: ignore[arg-type]
    asked.of_copy = lambda copy: voice.numbers
    first(voice, asked, Failures())
    assert heard == [len(voice.numbers)]


def test_a_clearer_copy_that_fails_leaves_the_words_as_they_were(
    tables: Tables, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    asked = []

    def fails(sound: Samples) -> Samples:
        asked.append(len(sound))
        raise ValueError("no copy")

    monkeypatch.setattr("projectq_engine.listening.decoding.first.enhanced", fails)
    voice, failures = Voice(tables).verse(36, 12), Failures()
    for ayah in range(13, 18):
        voice.pause(0.5).verse(36, ayah, clear=0)
    first_words = FirstWords(voice.heard, Answers(voice), tables, failures)
    for words in (first_words.found().words, first_words.found({(36, 13)}).words):  # as in a second round
        assert places(voice, words) == f"36:12:1-{tables.quran.length[(36, 12)]}"
    assert failures.of == ["clearer copy"] and "clearer copy" in caplog.text
    assert len(asked) == 1, "what failed once fails again"


def test_a_copy_that_got_no_memory_is_no_copy_that_failed(tables: Tables, monkeypatch: pytest.MonkeyPatch) -> None:
    """torch says so with an error that others use for our mistakes."""

    def short(*_: Any) -> Any:
        raise RuntimeError("[enforce fail at alloc_cpu.cpp:127] DefaultCPUAllocator: can't allocate memory")

    monkeypatch.setattr("projectq_engine.listening.decoding.first.enhanced", lambda sound: sound)
    voice, failures = Voice(tables).verse(36, 12), Failures()
    for ayah in range(13, 18):
        voice.pause(0.5).verse(36, ayah, clear=0)
    heard = voice.heard
    monkeypatch.setattr("torch.fft.rfft", short)
    with pytest.raises(EngineError, match="can't allocate memory") as raised:
        FirstWords(heard, Answers(voice, copy=voice), tables, failures).found()
    assert raised.value.retryable and not failures.of


def from_a_copy(voice: Voice, there: Iterable[int], verses: Iterable[Verse]) -> bool:
    """Is all taken that is said beside the words that were there? `there`: which of the words that are said."""
    known = [voice.said[n] for n in there]
    new = [word for word in voice.said if word not in known]
    evidence = Evidence(Fit(voice.tables.writing.stream), voice.numbers, None)
    tables = voice.tables
    passages = [Passage(run) for run in one_after_the_other(known)]
    found = added(passages, [Passage(new)], [*verses], evidence, voice.flow, tables.quran, tables.writing)
    taken = [word for passage in found for word in passage.words if word in new]
    assert taken in ([], new)
    return bool(taken)


@pytest.mark.parametrize(("away", "taken"), [(0.5, True), (3.5, False)])
def test_a_word_of_a_copy_that_fills_a_hole_needs_no_other_evidence(tables: Tables, away: float, taken: bool) -> None:
    """36:12 with one word missing. By itself, one word has too few letters to be believed."""
    voice = Voice(tables).verse(36, 12, 1, 5).pause(away).verse(36, 12, 6, 6).pause(0.5).verse(36, 12, 7)
    assert from_a_copy(voice, [n for n in range(len(voice.said)) if n != 5], [(36, 12)]) is taken


@pytest.mark.parametrize("breath", [False, True])
@pytest.mark.parametrize(
    ("before", "new", "after"),
    [
        ((36, 20), (36, 12), None),  # an earlier verse than the one before
        (None, (36, 20), (36, 12)),  # a later one than the one after
        ((36, 12), (36, 20), (36, 13)),  # the same, but the breath is missing before it
    ],
)
def test_words_of_a_copy_against_the_text_need_a_breath_between(
    tables: Tables, before: Verse | None, new: Verse, after: Verse | None, breath: bool
) -> None:
    """Without one they are the end of a sung word, however well they fit."""

    def between(voice: Voice, breath: bool) -> Voice:
        return voice.pause(0.6) if breath else voice.hold(0.1)

    voice = Voice(tables)
    if before:
        between(voice.verse(*before), breath)
    first = len(voice.said)
    voice.verse(*new)
    last = len(voice.said)
    if after:
        between(voice, breath or before is not None).verse(*after)
    known = [n for n in range(len(voice.said)) if not first <= n < last]
    assert from_a_copy(voice, known, [(36, n) for n in range(10, 22)]) is breath


@pytest.mark.parametrize(("words", "taken"), [(3, False), (4, True)])
def test_without_a_known_surah_three_words_of_a_copy_are_not_enough(tables: Tables, words: int, taken: bool) -> None:
    voice = Voice(tables).verse(112, 1).pause(1).verse(36, 20, 1, words)
    letters = tables.writing.letters_of(word.number for word in voice.said[4:7])
    assert len(letters) >= ENOUGH_LETTERS, "or they are refused for another reason"
    assert from_a_copy(voice, range(4), []) is taken
    assert from_a_copy(voice, range(4), [(36, 20)]), "with a known surah they are"


def test_talk_that_the_main_model_follows_needs_no_clearer_copy(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12).pause(0.5).talk("مرحبا بكم في هذا البرنامج الجديد عن الطبخ والسفر " * 5)
    assert places(voice, found(voice)) == f"36:12:1-{tables.quran.length[(36, 12)]}"
