"""Where captions end, when they are on the screen, and what is said about them."""

import json
import math
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from projectq_engine.listening.captions import notes
from projectq_engine.listening.captions.attack import attacks_again
from projectq_engine.listening.captions.between import MEASURES, Placed, between
from projectq_engine.listening.captions.captioned import captioned
from projectq_engine.listening.captions.cuts import cuts
from projectq_engine.listening.captions.doubts import Doubts
from projectq_engine.listening.captions.edges import as_shown, with_heard_edges
from projectq_engine.listening.captions.likely import Trees
from projectq_engine.listening.captions.notes import Told
from projectq_engine.listening.captions.phrasing import Phrasing
from projectq_engine.listening.captions.times import Shown, shown
from projectq_engine.listening.decoding.heard import Heard, Tables
from projectq_engine.listening.failures import Failures
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.sound import RATE
from projectq_engine.listening.sound.flow import Flow
from projectq_engine.listening.sound.measured import Measured
from projectq_engine.listening.words import Passage, Word, as_passages
from projectq_engine.quran import Quran
from voices import Answers, Voice, make_folder, make_tables, places


def recording_of(voice: Voice) -> Recording:
    return Recording(voice.tables, voice.heard, Answers(voice), voice.said, seed=1)


def placed(voice: Voice) -> list[Placed]:
    passages = as_passages(voice.said, voice.tables.quran)
    return [Placed(word, n) for n, passage in enumerate(passages) for word in passage.words]


# The model that learned from people


@pytest.fixture
def trees(tmp_path: Path) -> Path:
    """Two trees. The first asks whether the pause is above half a second, the second whether the last measure is."""
    return trees_that_ask(tmp_path, len(MEASURES) - 1)


def trees_that_ask(folder: Path, last: int) -> Path:
    np.savez(
        folder / "trees.npz",
        roots=np.array([0, 3], np.int32),
        asks=np.array([MEASURES.index("dip"), -1, -1, last, -1, -1], np.int32),
        limits=np.array([0.5, 0, 0, 0.5, 0, 0]),
        if_less=np.array([1, -1, -1, 4, -1, -1], np.int32),
        if_more=np.array([2, -1, -1, 5, -1, -1], np.int32),
        answers=np.array([0, 0.1, 1.0, 0, 0.2, 0.6]),
    )
    return folder / "trees.npz"


def test_the_trees_answer_together(trees: Path) -> None:
    measures = np.zeros((5, len(MEASURES)))
    measures[:, MEASURES.index("dip")] = [0.4, 0.5, 0.6, math.nan, 0.6]
    measures[4, -1] = 1
    assert Trees(trees).likely(measures) == pytest.approx([0.15, 0.15, 0.6, 0.15, 0.8])
    assert len(Trees(trees).likely(measures[:0])) == 0


@pytest.mark.parametrize("more", [-1, 1])
def test_trees_that_learned_from_other_measures_are_refused(tmp_path: Path, more: int) -> None:
    """They would answer all the same, and wrongly."""
    with pytest.raises(ValueError, match="measures"):
        Trees(trees_that_ask(tmp_path, len(MEASURES) - 1 + more))


# What is measured between two words


def test_a_pause_is_measured(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 4).pause(0.6).verse(36, 12, 5, 8)
    rows = [
        dict(zip(MEASURES, row, strict=True)) for row in between(placed(voice), voice.flow, tables.quran, lambda _: 2)
    ]
    assert len(rows) == 7
    before, at, after = rows[2:5]
    assert at["dip"] == pytest.approx(0.6, abs=0.05) and at["breathes"] and not before["breathes"]
    assert at["gap"] == pytest.approx(0.7, abs=0.01) and at["pause"] == pytest.approx(7, abs=0.2)
    assert at["silence"] == pytest.approx(0.6, abs=0.05) and before["silence"] == 0
    assert (after["silence_before"], before["silence_after"]) == (at["silence"], at["silence"])
    assert at["silence_rank"] == 1 and before["silence_rank"] == 0
    assert at["place"] == 4 and at["words_left"] == 10 and at["punctuation"] == 2


def test_the_signs_in_the_text_are_known(tables: Tables) -> None:
    quran = tables.quran
    signs = {"sign_go_on": "ۖ", "sign_stop": "ۗ", "sign_either": "ۚ", "sign_must": "ۘ", "sign_other": "ۙ"}
    for name, sign in signs.items():
        number = next(n for n, word in enumerate(quran.words) if word.endswith(sign) and not quran.ends_verse(n))
        voice = Voice(tables).words([number, number + 1])
        (row,) = between(placed(voice), voice.flow, quran, lambda _: 0)
        found = {measure for measure, value in zip(MEASURES, row, strict=True) if measure.startswith("sign") and value}
        assert found == {name}


def test_beside_a_formula_only_the_voice_counts(tables: Tables) -> None:
    voice = Voice(tables).formula("basmala").pause(0.4).verse(36, 1)
    row = dict(zip(MEASURES, between(placed(voice), voice.flow, tables.quran, lambda _: 3)[3], strict=True))
    assert row["ends_verse"] == row["ends_passage"] == 1 and row["punctuation"] == row["place"] == 0
    assert row["dip"] > 0.3


# The cuts


def cut(
    voice: Voice,
    likely: float | Sequence[float] = 0.05,
    is_bound: Callable[[int], bool] = lambda _: False,
    has_english: Callable[[int], bool] = lambda _: True,
) -> list[int]:
    """How many words each caption has."""
    words = placed(voice)
    ends = np.full(len(words) - 1, likely) if isinstance(likely, float) else np.array(likely, float)
    found = cuts(words, ends, recording_of(voice), is_bound, has_english)
    assert [n for places in found for n in places] == list(range(len(words)))
    return [len(places) for places in found]


@pytest.mark.parametrize(
    ("say", "found"),
    [
        (lambda v: v.verse(36, 12, 1, 4).pause(1).verse(36, 12, 5, 8), [4, 4]),
        (lambda v: v.verse(36, 12, 1, 4).pause(0.6).verse(36, 12, 5, 8), [4, 4]),
        (lambda v: v.verse(36, 12, 1, 4).pause(0.3).verse(36, 12, 5, 8), [8]),
        (lambda v: v.verse(36, 1).verse(36, 2), [1, 2]),
        (lambda v: v.formula("basmala").verse(36, 1), [4, 1]),
        (lambda v: v.verse(36, 12, 1, 4).verse(36, 12, 3, 6), [4, 4]),
        (lambda v: v.verse(36, 12, 1, 4).hold(2).verse(36, 12, 5, 8), [8]),
        (lambda v: v.verse(36, 12, 1, 4).hold(5).verse(36, 12, 5, 8), [4, 4]),
    ],
    ids=["a pause", "a short one", "a breath", "a verse", "a formula", "a leap", "a held vowel", "five seconds"],
)
def test_what_ends_a_caption(tables: Tables, say: Callable[[Voice], Voice], found: list[int]) -> None:
    assert cut(say(Voice(tables))) == found


def test_a_short_pause_leaves_no_word_alone(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 4).pause(0.6).verse(36, 12, 5, 5).pause(0.7).verse(36, 12, 6, 8)
    assert cut(voice) == [5, 3], "the shorter one goes"
    voice = Voice(tables).verse(36, 12, 1, 4).pause(1).verse(36, 12, 5, 5).pause(1).verse(36, 12, 6, 8)
    assert cut(voice) == [4, 1, 3]
    voice = Voice(tables).verse(36, 12, 1, 1).pause(0.6).verse(36, 12, 2, 5)
    assert cut(voice) == [5]


def test_the_model_says_where_a_long_verse_is_cut(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12)
    likely = [0.02] * 13
    likely[3] = likely[8] = 0.8
    assert cut(voice, likely) == [4, 5, 5]
    voice = Voice(tables).verse(36, 12, 1, 4).hold(2).verse(36, 12, 5, 8)
    assert cut(voice, [0.02] * 3 + [0.6] + [0.02] * 3) == [4, 4]


def test_no_caption_is_too_long(tables: Tables) -> None:
    voice = Voice(tables).verse(35, 18)
    lengths = cut(voice, 0.001)
    assert max(lengths) <= 12
    words = [one.word for one in placed(voice)]
    ends = np.cumsum(lengths)
    assert all(words[end - 1].end - words[end - n].start <= 12 for end, n in zip(ends, lengths, strict=True))


@pytest.mark.parametrize(("held", "whole"), [(0.6, True), (1.3, False)])
def test_a_caption_has_twelve_seconds(tables: Tables, held: float, whole: bool) -> None:
    """Eight words with a long vowel after each, and nothing else that would end a caption."""
    voice = Voice(tables)
    for n in range(1, 9):
        voice.verse(36, 12, n, n).hold(held)
    seconds = voice.said[-1].end - voice.said[0].start
    lengths = cut(voice, 0.001)
    assert (lengths == [8]) is whole is (seconds <= 12)
    ends = np.cumsum(lengths).tolist()
    assert all(voice.said[end - 1].end - voice.said[end - n].start <= 12 for end, n in zip(ends, lengths, strict=True))


def test_one_word_may_take_longer(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 3)
    voice.said[1].end += 13
    voice.said[2].start, voice.said[2].end = voice.said[1].end, voice.said[1].end + 0.5
    assert 1 in cut(voice, 0.001)


@pytest.mark.parametrize(
    ("held", "likely", "found"),
    [(2, 0.5, [2, 2]), (1.3, 0.5, [4]), (2, 0.49, [4]), (5, 0.001, [2, 2])],
    ids=["a gap that the model takes for an end", "a shorter one", "the model does not", "a long one"],
)
def test_a_gap_ends_a_caption_if_the_model_says_so(
    tables: Tables, held: float, likely: float, found: list[int]
) -> None:
    """The model alone would leave the four words together."""
    voice = Voice(tables).verse(36, 12, 1, 2).hold(held).verse(36, 12, 3, 4)
    assert cut(voice, [0.001, likely, 0.001]) == found


def test_a_verb_is_not_torn_from_its_subject(tables: Tables) -> None:
    likely = [0.02] * 13
    likely[4] = likely[8] = 0.45
    voice = Voice(tables).verse(36, 12)
    verb = voice.said[4].number
    assert 5 in np.cumsum(cut(voice, likely))
    assert 5 not in np.cumsum(cut(voice, likely, lambda number: number == verb))
    likely[4] = 0.6
    assert 5 in np.cumsum(cut(voice, likely, lambda number: number == verb)), "the model is sure"
    likely[4] = 0.45
    voice = Voice(tables).verse(36, 12, 1, 5).pause(0.35).verse(36, 12, 6)
    assert 5 in np.cumsum(cut(voice, likely, lambda number: number == verb)), "he breathes"


@pytest.mark.parametrize(
    ("surah", "ayah", "likely", "torn", "whole"),
    [
        (4, 102, [0.144, 0.19, 0.166, 0.155, 0.079, 0.325, 0.472, 0.398, 0.162, 0.182, 0.156], [7, 5], [6, 6]),
        (59, 18, [0.204, 0.171, 0.186, 0.03, 0.241, 0.285, 0.261, 0.073, 0.044, 0.392, 0.045], [6, 6], [7, 5]),
    ],
    ids=["let stand | a party", "and let look | a soul"],
)
def test_the_two_captions_for_which_there_is_that_rule(
    tmp_path: Path, trees: Path, surah: int, ayah: int, likely: list[float], torn: list[int], whole: list[int]
) -> None:
    """With what the model said of two real recordings, `jaber-nisa` and `t__s_alafasy_059__tempo150`."""
    tables = make_tables(make_folder(tmp_path, [(surah, ayah, ayah + 1)]))
    length, verb = tables.quran.length, torn[0]
    none = {f"{s}:{a}": "0" * length[(s, a)] for s, a in tables.quran.verses}
    marked = {f"{surah}:{ayah}": "0" * (verb - 1) + "1" + "0" * (length[(surah, ayah)] - verb)}
    (tmp_path / "words.json").write_text(json.dumps({verse: [digits, digits] for verse, digits in none.items()}))
    (tmp_path / "bound.json").write_text(json.dumps(none | marked))
    known = Phrasing(tables.quran, tmp_path / "words.json", tmp_path / "bound.json", trees)
    voice = Voice(tables).verse(surah, ayah, 1, 12)
    assert cut(voice, likely) == torn
    assert cut(voice, likely, known.is_bound) == whole


def test_no_caption_is_without_english(tables: Tables) -> None:
    likely = [0.02] * 13
    likely[3] = likely[5] = 0.7
    voice = Voice(tables).verse(36, 12)
    two = {word.number for word in voice.said[4:6]}
    assert cut(voice, likely)[:2] == [4, 2]
    assert not {4, 6} <= set(np.cumsum(cut(voice, likely, has_english=lambda number: number not in two)).tolist())


def attacking(tables: Tables, dip: float = 8, rise: float = 40, gap: float = 0.8) -> tuple[Voice, Recording]:
    """Between the fourth word and the fifth the level dips, but there is no pause, and the high notes of the fifth
    begin suddenly. dip, rise: in decibels. gap: seconds."""
    voice = Voice(tables).verse(36, 12, 1, 4).hold(gap - 0.1).verse(36, 12, 5, 8)
    word, after = voice.said[3:5]
    time = np.arange(len(voice.sound)) / RATE
    level = np.full(len(voice.symbols) * 2, -20.0, np.float32)
    level[int(after.start * 100) - 12 : int(after.start * 100) - 4] -= dip
    flow = Flow(Measured(level, np.zeros_like(level), np.zeros_like(level)))
    assert not flow.pauses
    quiet = (time > word.end + 0.2) & (time < after.start)
    high = np.where(quiet, 0.1 / 10 ** (rise / 20), 0.1) * np.sin(2 * np.pi * 3000 * time)
    heard = Heard(tables, (high + voice.sound * 1e-6).astype(np.float32), voice.numbers, flow)
    return voice, Recording(tables, heard, Answers(voice), voice.said, seed=1)


@pytest.mark.parametrize(
    ("how", "found"),
    [
        ({}, [4, 4]),
        ({"dip": 6}, [4, 4]),
        ({"dip": 4}, [8]),
        ({"rise": 17}, [4, 4]),
        ({"rise": 11}, [8]),
        ({"gap": 0.6}, [4, 4]),
        ({"gap": 0.5}, [8]),
    ],
    ids=["clear", "a small dip", "none", "a small rise", "none in the high notes", "soon", "too soon"],
)
def test_a_sharp_attack_after_a_dip_is_a_new_phrase(tables: Tables, how: dict[str, float], found: list[int]) -> None:
    voice, recording = attacking(tables, **how)
    ends = np.full(len(voice.said) - 1, 0.001)
    lengths = [len(places) for places in cuts(placed(voice), ends, recording, lambda _: False, lambda _: True)]
    assert lengths == found


def test_a_particle_does_not_end_a_phrase(tables: Tables) -> None:
    voice, recording = attacking(tables)
    word, after = voice.said[3:5]
    of = tables.writing.letters
    for letters, ends in ((4, True), (3, False)):
        other = replace(word, number=next(n for n in range(tables.quran.count) if len(of(n)) == letters))
        assert attacks_again(other, after, recording) is ends
    formula = replace(word, number=tables.quran.formulas["basmala"][3])
    assert not attacks_again(formula, after, recording)


# When a word is on the screen


def test_letters_beside_a_word_that_are_its_own_give_it_time(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12).hold(1)
    recording = recording_of(voice)
    word = max(voice.said[2:-2], key=lambda one: one.length)
    n = voice.said.index(word)
    late = [*voice.said[:n], replace(word, end=word.end - 0.3), *voice.said[n + 1 :]]
    early = [*voice.said[:n], replace(word, start=word.start + 0.3), *voice.said[n + 1 :]]
    assert with_heard_edges(late, recording)[n].end == pytest.approx(word.end, abs=0.1)
    assert with_heard_edges(early, recording)[n].start == pytest.approx(word.start, abs=0.05)
    assert late[n].end == word.end - 0.3, "the words that were given stay as they are"
    other = [replace(one, number=voice.said[n - 1].number) if one is late[n] else one for one in late]
    assert with_heard_edges(other, recording)[n].end == late[n].end, "they are the letters of another word"
    one_letter = [*voice.said[:n], replace(word, end=word.end - 0.15), *voice.said[n + 1 :]]
    assert with_heard_edges(one_letter, recording)[n].end == one_letter[n].end, "one letter may be anybody's"


@pytest.mark.parametrize(("silent", "quieter", "own"), [(0.1, 50, True), (0.2, 50, False), (0.2, 20, True)])
def test_letters_behind_a_silence_are_not_of_the_word_before_it(
    tables: Tables, silent: float, quieter: float, own: bool
) -> None:
    voice = Voice(tables).verse(36, 12).hold(1)
    word = max(voice.said[2:-2], key=lambda one: one.length)
    n, end = voice.said.index(word), word.end - 0.3
    level = np.full(len(voice.symbols) * 2, -20.0, np.float32)
    level[round(end * 100) : round((end + silent) * 100)] -= quieter
    flow = Flow(Measured(level, np.zeros_like(level), np.zeros_like(level)))
    heard = Heard(tables, voice.sound, voice.numbers, flow)
    recording = Recording(tables, heard, Answers(voice), voice.said, seed=1)
    late = [*voice.said[:n], replace(word, end=end), *voice.said[n + 1 :]]
    assert (with_heard_edges(late, recording)[n].end > end) is own


def test_a_word_is_long_enough_to_be_seen() -> None:
    words = [Word(1, 0, 0.5), Word(2, 0.5, 0.52), Word(3, 1, 1.5), Word(4, 1.5, 1.504)]
    times = [(word.start, word.end) for word in as_shown(words, 1.504)]
    assert times == [(0, 0.5), (0.5, 0.8), (1, 1.38), (1.38, 1.5)]
    over = as_shown([Word(1, 0, 1.2), Word(2, 1, 2)], 2)
    assert [(word.start, word.end) for word in over] == [(0, 1), (1, 2)]


# When a caption is on the screen


def times(voice: Voice, *lengths: int) -> list[tuple[float, float]]:
    ends = np.cumsum(lengths).tolist()
    captions = [range(end - n, end) for end, n in zip(ends, lengths, strict=True)]
    return [(one.start, one.end) for one in shown(voice.said, captions, recording_of(voice))]


def test_a_caption_stays_for_half_of_the_pause(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 4).pause(0.6).verse(36, 12, 5, 8).pause(3)
    (_, first), (begins, last) = times(voice, 4, 4)
    end = voice.said[3].end + 0.1  # it sounds until then
    assert first == pytest.approx(end + 0.3, abs=0.05) and begins == voice.said[4].start
    assert last == pytest.approx(voice.said[7].end + 0.1 + 0.6, abs=0.05)


def test_a_caption_goes_when_the_next_word_comes(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 8)
    (_, end), (begins, _) = times(voice, 4, 4)
    assert begins - 0.06 <= end <= begins


def test_a_caption_stays_while_the_last_vowel_is_held(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 4).sing(1.5).pause(0.3).sing(1.2).pause(2).verse(36, 13)
    end = voice.said[3].end + 0.1 + 1.5 + 0.3 + 1.2
    assert times(voice, 4, 8)[0][1] == pytest.approx(end + 0.6, abs=0.06)


def test_a_caption_begins_with_the_sound_of_its_word(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 4).pause(1).sing(1).verse(36, 12, 5, 8)
    begins = times(voice, 4, 4)[1][0]
    assert begins == pytest.approx(voice.said[4].start - 1, abs=0.05)


TAILS: dict[str, tuple[Callable[[Voice], Voice], float]] = {
    # What is heard after the last word, and how long after that word its caption goes.
    "a voice for three seconds": (lambda v: v.sing(2.4).pause(2), 2.5 + 0.6),
    "ten seconds at most": (lambda v: v.sing(40), 10),
    "echo is no voice": (lambda v: v.hold(5).pause(2), 0.6),
    "a voice, and then echo": (lambda v: v.sing(2).hold(3).pause(2), 2.1 + 0.6),
    "a short echo": (lambda v: v.hold(2).pause(2), 2.1 + 0.6),
    "somebody speaks": (lambda v: v.sing(1).talk("شكرا جزيلا").sing(3).pause(2), 1.1),
    "less than five letters are nobody": (lambda v: v.sing(1).talk("شكر").sing(3).pause(2), 1.1 + 0.4 + 3 + 0.6),
}


@pytest.mark.parametrize("name", TAILS)
def test_a_caption_does_not_stay_for_minutes(tables: Tables, name: str) -> None:
    say, stays = TAILS[name]
    voice = Voice(tables).verse(36, 12)
    last = voice.said[-1].end
    say(voice)
    assert times(voice, 14)[0][1] - last == pytest.approx(stays, abs=0.12)


def test_a_louder_sound_does_not_hide_the_end(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12)
    last = voice.said[-1].end
    level = np.full(round(last * 100) + 400, -60.0, np.float32)
    level[: round(last * 100) + 80] = -30
    level[round(last * 100) + 80 : round(last * 100) + 380] = 0
    flat = np.zeros_like(level)
    heard = Heard(tables, voice.sound, voice.hold(5).numbers[: len(level) // 2], Flow(Measured(level, flat, flat)))
    recording = Recording(tables, heard, Answers(voice), voice.said, seed=1)
    (one,) = shown(voice.said, [range(14)], recording)
    assert last + 0.7 <= one.end <= last + 0.85


# Doubts


def test_words_that_are_not_heard_are_doubted(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12)
    end = voice.now
    voice.hold(3)
    doubts = Doubts(recording_of(voice))
    assert doubts.about(voice.said) == []
    wrong = [replace(word, start=end + n * 0.5, end=end + n * 0.5 + 0.4) for n, word in enumerate(voice.said[:5])]
    assert doubts.about(wrong) == ["weak_sound"]
    squeezed = [replace(word, start=n * 0.1, end=n * 0.1 + 0.1) for n, word in enumerate(voice.said[:5])]
    assert "too_fast" in doubts.about(squeezed)


def test_a_short_piece_that_stands_elsewhere_too_is_doubted(tables: Tables) -> None:
    voice = Voice(tables).verse(26, 9, 1, 2)
    short = [replace(word, start=n * 0.3, end=n * 0.3 + 0.3) for n, word in enumerate(voice.said)]
    assert "short_lookalike" in Doubts(recording_of(voice)).about(short)
    words, same = tables.quran.numbers((36, 12)), tables.writing.same_letters
    only_here = next(n for n in words if sum(same(n, other) for other in range(tables.quran.count)) == 1)
    assert "short_lookalike" not in Doubts(recording_of(voice)).about([Word(only_here, 0, 0.6)])


def test_letters_that_are_said_by_their_names_are_not_doubted(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12)
    assert Doubts(recording_of(voice)).about([Word(tables.quran.start[(36, 1)], 0, 1)]) == []
    formula = [Word(number, 0, 1) for number in tables.quran.formulas["basmala"]]
    assert Doubts(recording_of(voice)).about(formula) == []


# Notes


def on_screen(voice: Voice, *lengths: int) -> list[Shown]:
    at, found = 0, []
    for count in lengths:
        own = voice.said[at : at + count]
        found.append(Shown(own, own[0].start, own[-1].end))
        at += count
    return found


def names(told: Sequence[Told], quran: Quran) -> list[tuple[str, int, int, bool | None]]:
    """The code, the first and the last word by their places, and whether they were probably recited."""
    return [
        (one.code, quran.places[one.words[0]].word, quran.places[one.words[-1]].word, one.probably_recited)
        for one in told
        if one.words
    ]


@pytest.mark.parametrize(
    ("say", "found"),
    [
        (lambda v: v.verse(36, 12, 1, 4).hold(2).verse(36, 12, 7), [("words_missing", 5, 6, True)]),
        (lambda v: v.verse(36, 12, 1, 4).pause(2).verse(36, 12, 7), [("words_missing", 5, 6, False)]),
        (lambda v: v.verse(36, 12, 1, 4).verse(36, 12, 7), [("words_missing", 5, 6, True)]),
        (lambda v: v.verse(36, 12, 1, 4).pause(2).verse(36, 12, 5), []),
        (lambda v: v.verse(36, 12, 1, 4).pause(2).verse(24, 4), []),
    ],
    ids=["with sound", "with a pause", "with no room", "none", "another surah"],
)
def test_words_that_are_missing_are_told(
    tables: Tables, say: Callable[[Voice], Voice], found: list[tuple[str, int, int, bool]]
) -> None:
    voice = say(Voice(tables))
    told = notes.of_missing(on_screen(voice, 4, len(voice.said) - 4), recording_of(voice))
    assert names([one for one in told if one.code == "words_missing"], tables.quran) == found


def test_words_that_are_shown_near_by_are_not_missing(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 5, 6).pause(1).verse(36, 12, 1, 4).pause(1).verse(36, 12, 7)
    told = notes.of_missing(on_screen(voice, 2, 4, 8), recording_of(voice))
    assert not [one for one in told if one.code == "words_missing"]


def test_a_verse_that_begins_or_stops_inside_with_sound_beside_it_is_told(tables: Tables) -> None:
    voice = Voice(tables).pause(1).hold(1).verse(36, 12, 3, 12).hold(1).pause(1)
    told = notes.of_missing(on_screen(voice, 10), recording_of(voice))
    assert names(told, tables.quran) == [("verse_open_start", 1, 2, True), ("verse_open_end", 13, 14, True)]
    assert told[0].voiced == pytest.approx(1, abs=0.1) and told[0].end == voice.said[0].start
    voice = Voice(tables).pause(2).verse(36, 12, 3, 12).pause(2)
    assert notes.of_missing(on_screen(voice, 10), recording_of(voice)) == []


def test_a_long_verse_that_is_shown_whole_is_not_open(tables: Tables) -> None:
    """More than half a minute lies between its beginning and its end, with something else that is no verse."""
    voice = Voice(tables).verse(35, 18, 1, 12).hold(0.8)
    for _ in range(8):
        voice.pause(2).formula("istiadha")
    voice.pause(2).hold(0.8).verse(35, 18, 13)
    captions = on_screen(voice, 12, *[5] * 8, len(voice.said) - 52)
    assert captions[-1].start - captions[0].words[-1].start > 30
    assert notes.of_missing(captions, recording_of(voice)) == []
    without = notes.of_missing([*captions[1:]], recording_of(voice))
    assert names(without, tables.quran) == [("verse_open_start", 1, 12, False)]


def test_sound_without_captions_is_told(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12).pause(1).hold(9).pause(1).verse(36, 13).pause(1).hold(7)
    (told,) = notes.of_missing(on_screen(voice, 14, len(voice.said) - 14), recording_of(voice))
    assert told.code == "sound_not_captioned" and told.voiced == pytest.approx(9, abs=0.2)


@pytest.mark.parametrize(
    ("say", "shown_words", "code"),
    [
        (lambda v: v.hold(12), 0, "no_recitation_found"),
        (lambda v: v.hold(5), 0, ""),
        (lambda v: v.pause(5), 0, "no_sound"),
        (lambda v: v.verse(36, 12).hold(30), 14, "mostly_unexplained"),
        (lambda v: v.verse(36, 12).hold(3), 14, ""),
    ],
)
def test_what_the_captions_do_not_explain_is_told(
    tables: Tables, say: Callable[[Voice], Voice], shown_words: int, code: str
) -> None:
    voice = say(Voice(tables))
    sound, unexplained, told = notes.of_sound(on_screen(voice, *[14] * bool(shown_words)), recording_of(voice))
    assert [one.code for one in told] == ([code] if code else [])
    assert 0 <= unexplained <= sound <= voice.now + 0.01


def test_words_that_were_put_in_are_told_while_they_are_shown(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12)
    own = [(word.number, word.start + 0.1, word.end - 0.1) for word in voice.said[3:6]]
    gone = (voice.said[9].number, 50.0, 50.5)
    (told,) = notes.of_words("words_inferred", [*own, gone], on_screen(voice, 14), tables.quran.count)
    assert told.words == tuple(word.number for word in voice.said[3:6]) and told.start == voice.said[3].start


# All together


@pytest.fixture
def phrasing(tables: Tables, tmp_path: Path, trees: Path) -> Phrasing:
    quran = tables.quran
    names = {f"{surah}:{ayah}": quran.length[(surah, ayah)] for surah, ayah in quran.verses}
    (tmp_path / "words.json").write_text(json.dumps({name: ["0" * n, "0" * n] for name, n in names.items()}))
    (tmp_path / "bound.json").write_text(json.dumps({name: "0" * n for name, n in names.items()}))
    return Phrasing(quran, tmp_path / "words.json", tmp_path / "bound.json", trees)


def test_a_recitation_gets_its_captions(tables: Tables, phrasing: Phrasing) -> None:
    voice = Voice(tables).formula("basmala").pause(1).verse(36, 12, 1, 7).pause(1.2).verse(36, 12, 8).pause(1)
    found = captioned(as_passages(voice.said, tables.quran), recording_of(voice), phrasing, Failures())
    assert [places(voice, one.words) for one in found.captions] == ["0:1:1-4", "36:12:1-7", "36:12:8-14"]
    assert not found.notes and not any(one.doubts or one.quoted for one in found.captions)
    assert found.unexplained == 0 < found.sound < voice.now
    for before, after in zip(found.captions, found.captions[1:], strict=False):
        assert before.start < before.end <= after.start


def test_a_verse_in_a_talk_is_quoted(tables: Tables, phrasing: Phrasing) -> None:
    talk = "شكرا جزيلا لكم جميعا على حضوركم في هذا المكان"
    voice = Voice(tables).talk(talk).talk(talk).talk(talk).verse(24, 4, 1, 6).talk(talk).talk(talk).talk(talk)
    found = captioned(as_passages(voice.said, tables.quran), recording_of(voice), phrasing, Failures())
    assert found.captions and all(one.quoted for one in found.captions)
    assert "quoted_in_speech" in [one.code for one in found.notes]


def test_nothing_recited_is_no_caption(tables: Tables, phrasing: Phrasing) -> None:
    found = captioned([], recording_of(Voice(tables).hold(12)), phrasing, Failures())
    assert found.captions == [] and [one.code for one in found.notes] == ["no_recitation_found"]


def test_what_failed_is_told_and_not_by_our_names_for_it(tables: Tables, phrasing: Phrasing) -> None:
    voice, failures = Voice(tables).verse(36, 12), Failures()
    failures.of += ["with_lost_edges", "clearer copy"]
    found = captioned(as_passages(voice.said, tables.quran), recording_of(voice), phrasing, failures)
    assert found.notes == [Told("correction_failed")] and len(found.captions) > 0


def test_a_word_of_a_formula_has_no_facts(phrasing: Phrasing, tables: Tables) -> None:
    word = tables.quran.formulas["basmala"][0]
    assert (phrasing.punctuation(word), phrasing.has_english(word), phrasing.is_bound(word)) == (0, True, False)


@pytest.mark.parametrize("wrong", ["punctuation", "english", "bound"])
def test_tables_of_another_text_are_refused(
    tables: Tables, tmp_path: Path, trees: Path, phrasing: Phrasing, wrong: str
) -> None:
    """As many words as the text in all, but one more in 36:1, and so one word too far from there to 36:12."""
    facts = json.loads((tmp_path / "words.json").read_text())
    pairs = json.loads((tmp_path / "bound.json").read_text())
    for verse, count in (("36:1", 2), ("36:12", 13)):
        if wrong == "bound":
            pairs[verse] = "0" * count
        else:
            facts[verse][wrong == "english"] = "0" * count
    (tmp_path / "words.json").write_text(json.dumps(facts))
    (tmp_path / "bound.json").write_text(json.dumps(pairs))
    with pytest.raises(ValueError, match="36:1 has 2 words, and 1 here"):
        Phrasing(tables.quran, tmp_path / "words.json", tmp_path / "bound.json", trees)


def test_passages_stay_as_they_are(tables: Tables, phrasing: Phrasing) -> None:
    """24:5 between other verses of its surah was found as its twin 3:89: the captions name it rightly."""
    voice = Voice(tables).verse(24, 4).pause(1).verse(24, 5).pause(1).verse(24, 6)
    first = tables.quran.start[(24, 5)]
    twin = tables.quran.start[(3, 89)]
    words = [
        replace(w, number=w.number - first + twin) if tables.quran.verse(w.number) == (24, 5) else w for w in voice.said
    ]
    passages: list[Passage] = as_passages(words, tables.quran)
    found = captioned(passages, recording_of(voice), phrasing, Failures())
    assert {tables.quran.verse(word.number)[0] for one in found.captions for word in one.words} == {24}
    assert any(tables.quran.verse(word.number)[0] == 3 for passage in passages for word in passage.words)
