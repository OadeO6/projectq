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
    return [(round(s.after, 3), round(s.seconds, 3)) for s in silences(at, held)]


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


def test_a_clock_that_is_set_back_takes_nothing_and_hides_nothing() -> None:
    assert found(clock((100, -1))) == []
    assert found(clock((60, -1), (100, 2))) == [(2, 2)]


@pytest.mark.parametrize("rate", [0.99, 1.001, 1.005])
def test_a_clock_that_is_a_little_fast_or_slow_is_followed(rate: float) -> None:
    """No word is torn by a silence. What it costs is in docs/engine.md."""
    assert found(clock(many=100_000, rate=rate)) == []
    assert found(clock((50_000, 2), many=100_000, rate=rate)) == [(1000, 2)]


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
