"""Repetitions that are found by their sound, and what else is measured of a voice."""

import math
from dataclasses import replace

import numpy as np
import pytest
from projectq_engine.listening.decoding.heard import Heard, Tables
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.passes.repeats import with_repeats
from projectq_engine.listening.sound import RATE, Samples
from projectq_engine.listening.sound.flow import Flow, left_over, time_after, together
from projectq_engine.listening.sound.held import HeldSound
from projectq_engine.listening.sound.likeness import Likeness
from projectq_engine.listening.sound.measured import Measured
from projectq_engine.listening.words import FORMULAS, REPEATED, Word, times_held
from projectq_engine.listening.writing import ROW
from voices import Answers, Voice, at_the_times_of, new, places


def sung(voice: Voice) -> Samples:
    """Each symbol has notes of its own, for as long as it is held."""
    samples = np.random.default_rng(1).normal(0, 0.01, len(voice.symbols) * 320 + 400)
    symbol = 0
    for row, said in enumerate(voice.symbols):
        symbol = said or symbol
        if voice.loud[row]:
            time = np.arange(320) / RATE + row * 0.02
            notes = np.random.default_rng(symbol).uniform(100, 5000, 4)
            samples[row * 320 : (row + 1) * 320] += 0.1 * np.sin(2 * np.pi * notes[:, None] * time).sum(0)
    return samples.astype(np.float32)


def repeated(voice: Voice, words: list[Word], reads: Voice | None = None) -> list[Word]:
    heard = Heard(voice.tables, sung(voice), voice.numbers, voice.flow)
    recording = Recording(voice.tables, heard, Answers(voice, second=reads), words, seed=1)
    return with_repeats([replace(word) for word in words], recording)


def around(voice: Voice) -> Voice:
    """Other sound, against which a likeness can be held."""
    for ayah in range(2, 10):
        voice.pause(0.5).verse(35, ayah)
    return voice.pause(0.5)


def test_a_clause_that_is_said_again_unheard_is_found_by_its_sound(tables: Tables) -> None:
    voice = around(Voice(tables).verse(36, 12).pause(0.6).verse(36, 12, 1, 14, clear=0.0))
    known = [*voice.said[:14], *voice.said[28:]]
    found = repeated(voice, known)
    assert at_the_times_of(found, voice.said) and len(new(found, REPEATED)) == 14


def test_other_words_do_not_sound_like_it(tables: Tables) -> None:
    voice = around(Voice(tables).verse(36, 12).pause(0.6).verse(24, 4, 1, 14, clear=0.0))
    known = [*voice.said[:14], *voice.said[28:]]
    assert new(repeated(voice, known), REPEATED) == []


def test_a_word_held_over_a_repetition_gives_way(tables: Tables) -> None:
    """The first word of the next verse was laid over all of it."""
    voice = around(Voice(tables).verse(36, 12).pause(0.6).verse(36, 12).pause(0.5).verse(36, 13))
    held = replace(voice.said[28], start=voice.said[14].start)
    found = repeated(voice, [*voice.said[:14], held, *voice.said[29:]])
    assert places(voice, found).startswith("36:12:1-14 36:12:1-14 36:13:1-")


@pytest.mark.parametrize(("formula", "stays"), [("istiadha", False), ("basmala", True)])
def test_an_istiadha_gives_way_and_a_basmala_does_not(tables: Tables, formula: str, stays: bool) -> None:
    """The same fault as in the holes of verses."""
    voice = around(Voice(tables).verse(36, 12).pause(2).verse(36, 12))
    numbers, again = tables.quran.formulas[formula], voice.said[14:28]
    said = [Word(n, w.start, w.end, FORMULAS) for n, w in zip(numbers, again[3:], strict=False)]
    found = repeated(voice, [*voice.said[:14], *said, *voice.said[28:]])
    assert len(new(found, REPEATED)) == 14 and len(new(found, FORMULAS)) == (len(said) if stays else 0)


def test_words_of_another_text_go_only_if_the_example_is_heard_better(tables: Tables) -> None:
    voice = around(Voice(tables).verse(36, 12).pause(2).verse(36, 12))
    other = [replace(word, number=tables.quran.start[(24, 4)] + n) for n, word in enumerate(voice.said[14:28])]
    found = repeated(voice, [*voice.said[:14], *other, *voice.said[28:]])
    assert places(voice, found).startswith("36:12:1-14 36:12:1-14 35:2:1-")
    spoken = around(Voice(tables).verse(36, 12).pause(2).verse(24, 4, 1, 14))
    assert at_the_times_of(repeated(spoken, spoken.said), spoken.said, 0)


# Likeness


def test_the_place_that_sounds_like_an_example_is_found_with_its_times(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12).pause(1).verse(36, 13).pause(1)
    start = voice.now
    voice.words(tables.quran.numbers((36, 12)), fast=True).pause(1)
    likeness = Likeness(sung(voice))
    example = (0.0, voice.said[13].end)
    (same,) = likeness.same(example, (voice.said[13].end, voice.now))
    assert same.start == pytest.approx(start, abs=0.1) and same.unlike < 0.2
    fifth = voice.said[4]
    begins, ends = same.times(fifth.start, fifth.end)
    again = voice.said[-10]
    assert begins == pytest.approx(again.start, abs=0.1) and ends == pytest.approx(again.end, abs=0.1)
    assert likeness.same(example, (start, start + 1)) == [], "there is no room"
    assert likeness.same((0.0, 0.3), (1, 5)) == [], "too short"


def test_chance_is_known_only_where_there_is_other_sound(tables: Tables) -> None:
    voice = around(Voice(tables).verse(36, 12))
    likeness, units = Likeness(sung(voice)), voice.flow.units(0.25)
    end = voice.said[13].end
    chance = likeness.by_chance((0, end), [(0, end)], units, 8, end)
    assert chance is not None and chance[0] > 0.3
    assert chance == likeness.by_chance((0, end), [(0, end)], units, 8, end), "always the same parts"
    assert likeness.by_chance((0, end), [(0, voice.now)], units, 8, end) is None
    assert Likeness(np.zeros(100, np.float32)).same((0, 1), (0, 1)) == []


# Held sound


def flow_of(level: list[tuple[float, float, float, float]]) -> Flow:
    """Seconds, decibels, pitch and steadiness of each part."""
    parts = [np.repeat(np.array([part[1:]], np.float32), round(part[0] * 100), axis=0) for part in level]
    loud, pitch, steady = np.concatenate(parts).T
    return Flow(Measured(loud, pitch, steady))


SPEECH, NOTE, SILENCE = (-20.0, 0.0, 0.3), (-22.0, 200.0, 0.95), (-70.0, 0.0, 0.0)


@pytest.mark.parametrize(
    ("parts", "over"),
    [
        ([(1, *NOTE), (1, *SILENCE)], 3.0),
        ([(1, *SPEECH), (1, *SILENCE)], 2.0),
        ([(1, *NOTE), (0.3, *SILENCE), (1.2, *NOTE), (1, *SILENCE)], 4.5),
        ([(1, *NOTE), (0.3, *SILENCE), (0.5, *NOTE), (1, *SILENCE)], 3.0),
        ([(1, *NOTE), (0.8, *SILENCE), (1.2, *NOTE), (1, *SILENCE)], 3.0),
        ([(1, -40.0, 200.0, 0.95), (1, *SILENCE)], 2.0),
        ([(0.2, *NOTE), (1, *SILENCE)], 2.0),
    ],
    ids=["a note", "no note", "after a breath", "a short sound after a dip", "too late", "an echo", "too short"],
)
def test_a_word_is_over_when_its_held_vowel_is(parts: list[tuple[float, float, float, float]], over: float) -> None:
    flow = flow_of([(2, *SPEECH), *parts])
    numbers = np.zeros((len(flow.level) // 2, 5), np.float32)
    assert HeldSound(flow, numbers).until(1, 2, 9, 2, None) == pytest.approx(over, abs=0.05)


def test_letters_in_a_note_are_another_word() -> None:
    flow = flow_of([(2, *SPEECH), (2, *NOTE), (1, *SILENCE)])
    numbers = np.zeros((250, 5), np.float32)
    numbers[110:180:10, 0] = -5  # seven letters in the note, from 2.2 s on
    assert HeldSound(flow, numbers).until(1, 2, 9, 2, None) == pytest.approx(2.6)


def test_the_sung_beginning_of_a_word_is_its_own() -> None:
    flow = flow_of([(1, *SILENCE), (3, *SPEECH), (1, *SILENCE)])
    held = HeldSound(flow, np.zeros((250, 5), np.float32))
    assert held.since(2.5, 0) == pytest.approx(1, abs=0.05) and held.since(2.5, 1.8) == 1.8
    assert held.since(1.1, 0) == 1.1 and held.since(4.6, 0) == 4.6
    assert held.between((1.0, 1.5), (2.5, 3)) == [(1.5, 2.5)]


def test_a_note_is_a_second_on_one_pitch() -> None:
    glide = [(0.1, -20.0, 200.0 * 1.06**n, 0.95) for n in range(15)]
    flow = flow_of([(1, *SPEECH), (1.5, *NOTE), (1, *SPEECH), (0.8, *NOTE), (1, *SPEECH), *glide])
    assert flow.held_notes == [pytest.approx((1, 2.5))]
    assert flow.notes_between(1.3, 9) == [pytest.approx((1.3, 2.5))] and flow.notes_between(1.8, 9) == []


# Parts of a sound


def test_what_is_left_of_a_sound() -> None:
    units = [(0.0, 2.0), (3.0, 5.0)]
    assert left_over(units, [(0.5, 1.0), (1.9, 3.2)], (0.2, 4.5), 0.2) == [
        pytest.approx((0.2, 0.5)),
        pytest.approx((1.0, 1.9)),
        pytest.approx((3.2, 4.5)),
    ]
    assert left_over(units, [(0.0, 1.9)], (0.0, 3.05), 0.2) == []
    # What only touches a unit, or two, takes nothing from it. What has no length divides it.
    assert left_over(units, [(2.0, 3.0), (5.0, 6.0)], (0.0, math.inf), 0.0) == units
    assert left_over(units, [(1.0, 1.0)], (0.0, math.inf), 1.0) == [(0.0, 1.0), (1.0, 2.0), (3.0, 5.0)]
    assert left_over(units, [(1.0, 1.0)], (0.0, math.inf), 1.5) == [(3.0, 5.0)]
    assert left_over(units, [(1.5, 3.5), (1.0, 4.0)], (0.0, math.inf), 1.0) == [(0.0, 1.0), (4.0, 5.0)]
    assert together([(3, 4), (0, 1), (1.5, 2), (1.2, 1.4)], 0.5) == [(0, 2), (3, 4)]


def test_a_time_in_parts_of_a_sound() -> None:
    parts = [(1.0, 2.0), (3.0, 5.0)]
    assert [time_after(parts, seconds) for seconds in (0, 0.5, 1, 1.5, 3, 9)] == [1, 1.5, 2, 3.5, 5, 5]
    assert time_after(parts, 1 + 1e-10) == pytest.approx(3) and time_after(parts, 1 + 1e-10, 1e-9) == pytest.approx(2)


def test_a_word_is_held_until_the_next_one_if_that_comes_soon() -> None:
    assert times_held([7, 8, 9], [2, 1, 1], [1.0, 1.2, 1.5, 3.0]) == [
        (7, 1.0, 1.5),
        (8, 1.5, pytest.approx(1.56)),
        (9, 3.0, pytest.approx(3.06)),
    ]
    assert ROW == 0.02
