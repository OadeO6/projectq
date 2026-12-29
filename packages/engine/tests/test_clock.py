"""Silence that a file's clock tells of, and clocks that are wrong. Made of blocks of 20 ms."""

import numpy as np
import pytest
from projectq_engine.preparing.clock import Seconds, Silence, between, silences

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


def test_so_it_is_when_the_clock_is_a_little_fast_as_well() -> None:
    """One packet in 80 is lost: after a wrong piece of 5 s the clock is 60 ms from where it was before."""
    assert found(clock((400, 16.384), (650, -16.384), rate=1.0125)) == []


def test_so_it_is_when_the_clock_trembles_as_well() -> None:
    trembles = np.random.default_rng(1).uniform(0, 0.04, 1000)
    for at in range(400, 420):
        assert sum(seconds for _, seconds in found(clock((at, 16.384), (at + 250, -16.384)) + trembles)) < 0.1, at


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


def test_how_fast_a_clock_may_run_to_be_believed() -> None:
    """200 s, with 2 s of nothing in the middle."""
    assert found(clock((5000, 2), many=10_000, rate=1.049)) == [(100, 6.9)]
    assert found(clock((5000, 2), many=10_000, rate=1.052)) == []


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
    assert off(clock(rate=1.1)) == 2, "too fast to be followed: here a packet in ten is lost"
    assert off(clock((400, 16.384), (600, -16.384))) == 0, "a jump that was taken back"


def test_so_it_is_where_the_clock_was_not_believed() -> None:
    """A packet in twelve is lost, and after each 6 s there is nothing for 3: no stretch runs with its sound, so nothing
    is put in, neither for the late start nor for the pauses."""
    n = np.arange(2000)
    at = (n + n // 11) * STEP + 1.5 + n // 300 * 3
    assert found(at) == [] and off(at) > 15


def test_a_jump_that_is_taken_back_only_after_long_is_told() -> None:
    """A piece of the file with a wrong time is no longer than 5 s, so this may have been a silence."""
    assert off(clock((0, 1.5), (3000, -1.5), many=6000)) == 1.5
    assert off(clock((400, 1.5), (650, -1.5))) == 0


def test_so_is_a_clock_that_leaves_the_sound_at_its_end() -> None:
    """For 3 s only, but nothing takes that back. It stands still, as ffmpeg writes it once it was set back."""
    at = clock()
    at[850:] = np.maximum(at[850:] - 2.5, at[850])
    assert found(at) == [] and off(at) == 2.5
    assert off(clock((998, 5))) == 0, "two blocks say nothing"


def test_so_are_blocks_that_say_nothing_one_by_one() -> None:
    """After every two of them 60 ms are lost, so there are never three between which the clock does not jump."""
    n = np.arange(1000)
    assert off((n + n // 2 * 3) * STEP) > 20


def test_a_recorder_that_sends_almost_nothing_in_a_pause_is_told() -> None:
    """Opus can do that: 4 s of voice, 4 s in which one block is sent every 0.4 s. The silence is right; but such blocks
    are not told from words that arrive one by one, so there is a doubt (plans/later.md)."""
    n = np.arange(100 * 400)
    in_turn = n % 400
    at = n[(in_turn < 200) | (in_turn % 20 == 19)] * STEP
    silent = found(at)
    assert len(silent) == 99 and all(abs(seconds - 3.8) < 0.03 for _, seconds in silent) and off(at) > 1


def test_words_that_come_one_by_one_before_a_silence_are_told() -> None:
    """20 s, then 25 s of which two blocks in five arrive, and 20 s again: 10 s of words in one piece, then silence."""
    n = np.arange(3250)
    at = n[(n < 1000) | (n >= 2250) | (n % 5 < 2)].astype(np.float64) * STEP
    assert len(found(at)) == 1 and off(at) > 5
    at = n[(n < 500) | (n >= 875) | (n % 5 < 2)].astype(np.float64) * STEP
    assert off(at) > 3, "3 s of words in 7.5 s"


def test_what_is_heard_of_the_silences_between_two_times() -> None:
    """10 s of sound, with 2 s of nothing after 3 s and 1 s after 6: by the clock from 3 to 5 and from 8 to 9."""
    both = [Silence(3, 2), Silence(6, 1)]
    assert between(both, 0, 13) == (both, 0)
    assert between(both, 1, 8.5) == ([Silence(2, 2), Silence(5, 0.5)], 0)
    assert between(both, 4, 13) == ([Silence(0, 1), Silence(3, 1)], 1), "it begins within the first"
    assert between(both, 6, 13) == ([Silence(2, 1)], 2), "1 s after the first"
    assert between(both, 5, 8) == ([], 2)
    assert between(both, 10, 13) == ([], 3)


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
