"""Silence that a file's clock tells of, and clocks that are wrong. Made of blocks of 20 ms."""

import numpy as np
import pytest
from projectq_engine.preparing.clock import Seconds, silences

STEP = 0.02


def clock(*jumps: tuple[int, float], many: int = 1000, rate: float = 1.0) -> Seconds:
    """When each block is played. jumps: from this block on, so many seconds later."""
    n = np.arange(many)
    return n * STEP * rate + sum((np.where(n >= at, by, 0.0) for at, by in jumps), np.zeros(many))


def found(at: Seconds, lengths: Seconds | None = None) -> list[tuple[float, float]]:
    """Of each silence, how much sound comes before it and how long it is."""
    held = np.full(len(at), STEP) if lengths is None else lengths
    return [(round(s.after, 3), round(s.seconds, 3)) for s in silences(at, held)[0]]


def off(at: Seconds) -> float:
    """By how many seconds a word may still be early or late."""
    return round(silences(at, np.full(len(at), STEP))[1], 2)


def test_a_clock_that_runs_with_the_sound_has_no_silence() -> None:
    assert found(clock()) == []


def test_silence_before_it_and_in_the_middle() -> None:
    assert found(clock((0, 1.5))) == [(0, 1.5)]
    assert found(clock((0, 1.5), (50, 2), (100, 12))) == [(0, 1.5), (1, 2), (2, 12)]


def test_a_silence_is_where_it_is_however_the_blocks_are_cut() -> None:
    """20 s in blocks of 20 ms, 20 s of 120, 20 s of 2.5: nothing is made of that, and a gap is in its place."""
    lengths = np.concatenate([np.full(1000, 0.02), np.full(167, 0.12), np.full(8000, 0.0025)])
    at = np.concatenate([[0.0], np.cumsum(lengths)[:-1]])
    assert found(at, lengths) == []
    assert found(np.where(at >= 30, at + 3, at), lengths) == [(30.08, 3)]


@pytest.mark.parametrize("many", [1, 2, 3, 250])
@pytest.mark.parametrize("by", [7200, 16.384, -16.384, -1.5])
def test_a_time_that_is_wrong_for_a_while_moves_nothing(many: int, by: float) -> None:
    """One damaged byte: a single block, or a whole piece of the file, for which the time stands once."""
    assert found(clock((400, by), (400 + many, -by))) == []
    assert found(clock((0, 1.5), (60, 2), (400, by), (400 + many, -by))) == [(0, 1.5), (1.2, 2)], "the others stay"
    assert found(clock((400, by), (400 + many, -by), (900, 2))) == [(18, 2)]


def test_a_clock_that_goes_back_and_forth() -> None:
    swings = [(n, 0.06 if n // 25 % 2 else -0.06) for n in range(25, 975, 25)]
    assert found(clock(*swings)) == []


def test_a_clock_that_stands_still_is_not_believed() -> None:
    """So ffmpeg writes a file on, once one of its times was far ahead."""
    at = clock()
    at[400:] = 7200
    assert found(at) == []


def test_the_last_blocks() -> None:
    assert found(clock((998, 5))) == [], "two say nothing"
    assert found(clock((997, 5))) == [(19.94, 5)]


def test_a_clock_that_is_set_back_takes_nothing_away() -> None:
    assert found(clock((100, -1))) == []
    assert found(clock((60, -1), (100, 2))) == [(2, 1)], "by then it is 1 s ahead of the sound, and not 2"
    assert found(clock((60, -2), (100, 1))) == [], "it is still behind"


@pytest.mark.parametrize(("rate", "ahead"), [(0.99, -10), (1.001, 1), (1.005, 5)])
def test_a_clock_that_is_a_little_fast_or_slow_is_caught_up_with_at_a_gap(rate: float, ahead: float) -> None:
    """No word is torn by a silence for it. What it costs until then is in docs/engine.md."""
    assert found(clock(many=100_000, rate=rate)) == []
    silent = [(1000, ahead + 2)] if ahead > 0 else []
    assert found(clock((50_000, 2), many=100_000, rate=rate)) == silent
    assert found(clock((50_000, -0.1), many=100_000, rate=rate)) == [], "set back is no gap"


def test_a_clock_that_falls_behind_and_catches_up_makes_no_silence() -> None:
    """A recorder that counts whole milliseconds, 23 for a block of 23.22, and sets itself right now and then: it is
    never ahead of the sound. Added up, its steps ahead made 34 s of silence in an hour."""
    block = 1024 / 44100
    n = np.arange(155_000)
    at = (n // 230 * 230) * block + (n % 230) * 0.023
    assert found(at, np.full(len(n), block)) == []


def test_there_is_never_more_silence_than_the_clock_is_ahead() -> None:
    n = np.arange(100_000)
    levels = np.array([0, 0.06, 0.12])[n // 50 % 3]
    assert sum(seconds for _, seconds in found(clock(many=100_000) + levels)) <= 0.12
    by_chance = np.random.default_rng(1)
    for _ in range(50):
        jumps = zip(by_chance.integers(0, 1000, 12).tolist(), by_chance.uniform(-3, 3, 12).tolist(), strict=True)
        at = clock(*jumps)
        assert sum(seconds for _, seconds in found(at)) <= max(0, (at - clock()).max()) + 0.01, "rounded"


def test_from_which_length_on_it_is_a_silence() -> None:
    assert found(clock((100, 0.06))) == [(2, 0.06)] and found(clock((100, 0.04))) == []


def test_how_far_a_word_may_still_be_off_is_told() -> None:
    assert off(clock()) == off(clock((0, 1.5), (100, 2))) == 0, "what is put in is right"
    assert off(clock((100, -2.5))) == 2.5, "nothing is taken away"
    assert off(clock((500, 2), rate=1.02)) == 0.2, "until the gap, and again after it"
    assert off(clock(rate=1.1)) == 1.4, "too fast to be followed: the last 6 s are off by more"
    assert off(clock((400, 16.384), (600, -16.384))) == 0, "a jump that was taken back"


def test_a_clock_that_trembles() -> None:
    trembles = np.resize([0, 0.02, 0.04], 1000)
    assert found(clock() + trembles) == []
    [(after, seconds)] = found(clock((90, 2)) + trembles)
    assert after == 1.8 and abs(seconds - 2) < 0.05


def test_blocks_that_do_not_say_when_they_are_played() -> None:
    at = clock((50, 2))
    at[[0, 10, 11, 60, 999]] = np.nan
    assert found(at) == [(1, 2)]
    at[50] = np.nan
    assert found(at) == [(1.02, 2)], "from the first that says it"
    assert found(np.full(9, np.nan)) == []
    at = clock((50, 2))
    at[60:70] = np.nan
    assert found(at) == [(1, 2)], "nor do many in a row move it"
