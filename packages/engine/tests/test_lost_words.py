"""Words that the search lost at the edges of a chain or of the recording, and that the reading model judges."""

from collections.abc import Callable, Sequence

import pytest
from projectq_engine.listening.decoding.heard import Tables
from projectq_engine.listening.passes.cut import with_cut_words
from projectq_engine.listening.passes.judged import FILLER
from projectq_engine.listening.passes.lost import with_lost_edges
from projectq_engine.listening.passes.recording import Recording
from projectq_engine.listening.words import CUT, LOST, Word
from voices import Answers, Voice, after, at_the_times_of, letters, new, without


def judge(
    wanted: str, likely: float, filler: float, others: float, backwards: float, then: str = ""
) -> Callable[[str, bool], float]:
    """A reading model that finds these texts so likely, before the words that are known to come then."""

    def of(text: str, back: bool) -> float:
        if text == f"{wanted} {then}".strip():
            return backwards if back else likely
        return 0 if text == then else filler if FILLER in text else others

    return of


def spelled(voice: Voice, words: Sequence[Word]) -> str:
    return " ".join(letters(voice.tables.quran.words[word.number]) for word in words)


def never(text: str, backwards: bool) -> float:
    return -30


# at the edge of a chain


@pytest.mark.parametrize("lost", [1, 2])
@pytest.mark.parametrize("at_end", [False, True])
def test_words_that_make_the_sound_likelier_are_added_to_a_chain(tables: Tables, at_end: bool, lost: int) -> None:
    voice = Voice(tables).pause(0.5).verse(36, 12, 2, 7).pause(0.5)
    gone = range(-lost, 0) if at_end else range(lost)
    found = after(with_lost_edges, voice, without(voice, *gone), likely=never)
    assert at_the_times_of(new(found, LOST), [voice.said[n] for n in gone])
    assert [word.number for word in found] == [word.number for word in voice.said]


def test_words_that_nobody_says_are_not_added(tables: Tables) -> None:
    voice = Voice(tables).hold(2).verse(36, 12, 2, 9).hold(2)
    assert not new(after(with_lost_edges, voice, voice.said, likely=never), LOST)


@pytest.mark.parametrize(("away", "there"), [(2, False), (4.5, True)])
def test_a_word_that_comes_next_in_time_is_not_lost(tables: Tables, away: float, there: bool) -> None:
    voice = Voice(tables).verse(36, 12, 1, 6).pause(away).verse(36, 12, 6, 9)
    found = new(after(with_lost_edges, voice, without(voice, 5), likely=never), LOST)
    assert [word.start < 6 for word in found] == ([True] if there else [])


@pytest.mark.parametrize(("length", "there"), [(0.04, True), (0.2, False)])
def test_a_spike_in_the_numbers_bounds_no_chain(tables: Tables, length: float, there: bool) -> None:
    voice = Voice(tables).verse(36, 12, 1, 6).pause(1)
    middle = voice.said[-1].middle
    spike = Word(tables.quran.start[(2, 254)] + 5, middle, middle + length)
    found = after(with_lost_edges, voice, [*without(voice, -1), spike], likely=never)
    assert bool(new(found, LOST)) is there


def test_a_chain_that_is_not_sure_itself_gets_no_words(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 5, clear=0).verse(36, 12, 6, 7).pause(1)
    assert not new(after(with_lost_edges, voice, without(voice, -1, -2), likely=never), LOST)


@pytest.mark.parametrize(
    ("likely", "filler", "others", "backwards", "there"),
    [
        (-5, -20, -20, -25, True),
        (-13, -30, -30, -40, False),  # not likely
        (-5, -7, -20, -25, False),  # nor is it clearly speech
        (-5, -20, -4, -25, False),  # another word is likelier
        (-5, -20, -6, -15, False),  # or about as likely
        (-5, -20, -6, -18, True),  # but the sound says very much for it
        (-5, -20, -20, -8, False),  # it would be likely in any sound
    ],
)
@pytest.mark.parametrize("at_end", [False, True])
def test_a_word_that_the_main_model_does_not_hear_is_judged(
    tables: Tables, at_end: bool, likely: float, filler: float, others: float, backwards: float, there: bool
) -> None:
    voice = Voice(tables).pause(0.5)
    if at_end:
        voice.verse(36, 12, 2, 7).verse(36, 12, 8, 8, clear=0.001)
    else:
        voice.verse(36, 12, 2, 2, clear=0.001).verse(36, 12, 3, 9)
    voice.pause(0.5)
    lost = voice.said[-1 if at_end else 0]
    then = "" if at_end else spelled(voice, voice.said[1:3])
    model = judge(spelled(voice, [lost]), likely, filler, others, backwards, then)
    found = new(after(with_lost_edges, voice, without(voice, -1 if at_end else 0), likely=model), LOST)
    assert [word.number for word in found] == ([lost.number] if there else [])


def test_the_model_judges_ten_times_in_ten_minutes(tables: Tables) -> None:
    voice = Voice(tables)
    for ayah in range(2, 12):
        voice.hold(1).verse(36, ayah, 2, 4).hold(1).pause(2)
    asked = Answers(voice, likely=never)
    with_lost_edges(voice.said, Recording(tables, voice.heard, asked, voice.said, seed=1))
    assert asked.times["judge"] == 10


def test_two_chains_do_not_claim_the_same_sound(tables: Tables) -> None:
    voice = Voice(tables).verse(109, 2).verse(109, 5).pause(1)
    (word,) = new(after(with_lost_edges, voice, without(voice, 4), likely=never), LOST)
    assert at_the_times_of([word], [voice.said[4]]) or word.number == tables.quran.start[(109, 3)]


def test_a_stub_of_the_lost_word_beside_it_goes(tables: Tables) -> None:
    voice = Voice(tables).verse(36, 12, 1, 6).pause(1)
    last = voice.said[-1]
    stub = Word(last.number, last.end + 0.3, last.end + 0.34)
    found = after(with_lost_edges, voice, [*voice.said[:-1], stub], likely=never)
    assert at_the_times_of(found, voice.said)


# at the edge of the recording


def cut_at_the_end(tables: Tables, said: str, held: float = 0.1, pause: float = 0.4) -> Voice:
    """The recording ends in the fifth word of 36:12."""
    return Voice(tables).verse(36, 12, 1, 4).pause(pause).talk(said).hold(held)


WHOLE = "ونكتب"


def test_a_word_that_the_end_cuts_is_known_by_its_first_letters(tables: Tables) -> None:
    voice = cut_at_the_end(tables, WHOLE[:3])
    found = after(with_cut_words, voice, voice.said, reads="ونك", likely=judge(WHOLE, -14, -20, -5, -30))
    (word,) = new(found, CUT)
    assert word.number == voice.said[-1].number + 1 and word.end == pytest.approx(voice.now, abs=0.03)
    assert word.start == pytest.approx(voice.now - 0.5, abs=0.06)


@pytest.mark.parametrize(
    ("likely", "filler", "others", "there"),
    [
        (-9, -20, -20, True),
        (-13, -20, -20, False),  # not likely
        (-9, -8, -20, False),  # less than nothing at all
        (-9, -20, -8, False),  # less than another word
    ],
)
def test_if_its_letters_are_not_heard_it_must_be_likely(
    tables: Tables, likely: float, filler: float, others: float, there: bool
) -> None:
    voice = cut_at_the_end(tables, "", held=0.5)
    found = after(with_cut_words, voice, voice.said, reads="ونك", likely=judge(WHOLE, likely, filler, others, -30))
    assert bool(new(found, CUT)) is there


@pytest.mark.parametrize(
    ("held", "pause", "reads"),
    [
        (0.1, 0.4, ""),  # nobody speaks
        (0.1, 0.4, FILLER),
        (1.4, 0.4, "ونك"),  # more than a piece
        (0.1, 4.5, "ونك"),  # far from the others
    ],
)
def test_what_is_no_piece_of_a_word_stays_as_it_is(tables: Tables, held: float, pause: float, reads: str) -> None:
    voice = cut_at_the_end(tables, WHOLE[:3], held, pause)
    found = after(with_cut_words, voice, voice.said, reads=reads or "x", likely=judge(WHOLE, -5, -20, -20, -30))
    assert not new(found, CUT)


@pytest.mark.parametrize(
    ("place", "following"),
    [((112, 4), "قل اعوذ"), ((114, 6), "قل")],
)
def test_nothing_follows_the_end_of_a_surah(tables: Tables, place: tuple[int, int], following: str) -> None:
    voice = Voice(tables).verse(*place).pause(0.4).talk(following)
    given = judge("قل", 0, -20, -20, -30)
    assert not new(after(with_cut_words, voice, voice.said, reads=following, likely=given), CUT)


def test_a_piece_of_sound_that_does_not_reach_the_edge_is_no_cut_word(tables: Tables) -> None:
    at_end = cut_at_the_end(tables, WHOLE[:3]).pause(0.4)
    at_start = Voice(tables).pause(0.4).talk("كتب").verse(36, 12, 6, 10).pause(1)
    for voice in (at_end, at_start):
        found = after(with_cut_words, voice, voice.said, reads="كتب", likely=lambda text, backwards: -len(text) / 99)
        assert not new(found, CUT)


@pytest.mark.parametrize(
    ("said", "likely", "filler", "reads", "there"),
    [
        ("كتب", -30, -40, "كتب", True),
        ("", -5, -40, "كتب", False),
        ("كتب", -30, -20, "كتب", False),  # less than nothing at all
        ("كتب", -30, -40, "", False),  # nobody speaks
    ],
)
def test_a_word_that_the_beginning_cuts_is_known_by_its_last_letters(
    tables: Tables, said: str, likely: float, filler: float, reads: str, there: bool
) -> None:
    voice = Voice(tables).hold(0.1).talk(said).hold(0.4 if not said else 0).verse(36, 12, 6, 10).pause(1)
    model = judge(WHOLE, likely, filler, -40, -40, spelled(voice, voice.said[:2]))
    found = after(with_cut_words, voice, voice.said, reads=reads or "x", likely=model)
    words = new(found, CUT)
    assert [word.number for word in words] == ([voice.said[0].number - 1] if there else [])
    assert all(word.start < 0.05 and word.end == voice.said[0].start for word in words)
