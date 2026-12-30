"""How well letters fit a stretch of sound, on numbers made up here."""

import itertools

import numpy as np
import pytest
from projectq_engine.listening.likelihood.aligned import aligned
from projectq_engine.listening.likelihood.evidence import LESS_SURE, SURE, Evidence
from projectq_engine.listening.likelihood.fit import NOT_THERE, Fit, likelihoods
from projectq_engine.listening.likelihood.spots import NOWHERE, Spots, spotted
from projectq_engine.listening.models import Numbers

STREAM = np.random.default_rng(1).integers(1, 9, 4000).astype(np.int32)


def said(symbols: list[int], clear: float = 0.9) -> Numbers:
    """A row for each symbol, 0 for nothing, with some noise."""
    likely = np.random.default_rng(2).uniform(0.001, 0.01, (len(symbols), 9))
    likely[np.arange(len(symbols)), symbols] = clear
    numbers: Numbers = np.log(likely / likely.sum(1, keepdims=True)).astype(np.float32)
    return numbers


def test_each_symbol_has_the_rows_in_which_it_is_likely() -> None:
    assert aligned(said([0, 3, 3, 0, 5, 0, 0, 5, 2]), [3, 5, 5, 2]).rows == [(1, 2), (4, 4), (7, 7), (8, 8)]


def test_a_symbol_that_is_nowhere_likely_has_a_row_too() -> None:
    first, unheard, last = aligned(said([3, 0, 0, 0, 5]), [3, 7, 5]).rows
    assert first == (0, 0) and 0 < unheard[0] < 4 and last == (4, 4)


@pytest.mark.parametrize("symbols", [[3, 4, 5, 6], [3, 3, 3]])  # between two that are the same, one row must be nothing
def test_a_stretch_without_room_has_no_rows(symbols: list[int]) -> None:
    assert aligned(said([3, 4, 5]), symbols).rows == [] and aligned(said([3, 0, 3, 0, 3, 6]), symbols).rows != []


def test_the_likelihood_is_that_of_all_ways_together() -> None:
    """Held against a count of every way there is."""
    numbers = said([0, 3, 0, 4, 4])
    for symbols in ([3, 4], [4], [4, 4], [3, 4, 3]):
        ways = [
            way
            for way in itertools.product(range(9), repeat=5)
            if [s for s, _ in itertools.groupby(way) if s] == symbols  # what stands several times in a row counts once
        ]
        total = np.log(sum(np.exp(sum(numbers[row, s] for row, s in enumerate(way))) for way in ways))
        assert likelihoods(numbers, [symbols])[0] == pytest.approx(total, abs=1e-4)


def test_letters_that_are_there_stand_out_and_others_do_not() -> None:
    letters = [3, 5, 2, 8, 1, 4, 7, 2]
    numbers = said([symbol for letter in letters for symbol in (letter, 0, 0)])
    fit = Fit(STREAM)
    assert fit.stands_out(numbers, letters) > SURE > 2 > fit.stands_out(numbers, letters[::-1])
    assert fit.stands_out(numbers, letters[:2]) == NOT_THERE


def test_the_second_model_counts_where_the_main_one_is_not_sure() -> None:
    letters = [3, 5, 2, 8, 1, 4, 7, 2]
    rows = [symbol for letter in letters for symbol in (letter, 0, 0)]
    clear, unclear, fit = said(rows), said([0] * len(rows)), Fit(STREAM)
    alone, both = Evidence(fit, unclear, None), Evidence(fit, unclear, lambda: clear)
    assert alone.stands_out(0, len(rows), letters) < SURE
    assert both.stands_out(0, len(rows), letters) == fit.stands_out(clear, letters) - LESS_SURE
    assert both.stands_out(-5, 4, letters) == NOT_THERE  # cut off at the beginning, it has no room

    def nobody() -> Numbers:
        raise AssertionError("the main model is sure")

    assert Evidence(fit, clear, nobody).stands_out(0, len(rows), letters) > SURE


def test_letters_are_spotted_in_their_order() -> None:
    numbers = said([0, 4, 0, 3, 0, 4, 2])
    likely, rows = spotted(numbers, np.array([3, 4, 2], np.int32))
    assert rows == [3, 5, 6] and likely == pytest.approx(numbers[rows, [3, 4, 2]].mean())
    assert spotted(said([3, 4]), np.array([3, 4, 2], np.int32)) == (-99, [])


def test_letters_that_are_spotted_stand_out_against_others() -> None:
    letters = np.array([3, 5, 2, 8, 1, 4, 7, 2], np.int32)
    numbers = said([0] * 10 + [symbol for letter in letters for symbol in (letter, 0)])
    spots = Spots(STREAM)
    there, not_there = spots.find(numbers, letters), spots.find(numbers, letters[::-1])
    assert there.stands_out > 3.5 > 2 > not_there.stands_out and there.rows == list(range(10, 26, 2))
    assert spots.between(numbers, 0.1, 9, letters).rows == there.rows, "the rows of the recording"
    assert spots.find(numbers, letters[:1]) == spots.find(numbers[:7], letters) == NOWHERE


def test_what_others_reach_is_the_same_as_spotting_each_of_them() -> None:
    numbers, spots = said([0, 4, 0, 3, 0, 4, 2, 0, 0, 7]), Spots(STREAM)
    starts = np.random.RandomState(12345).randint(0, len(STREAM) - 100, size=4000)[:24]
    likely = [spotted(numbers, STREAM[start : start + 4])[0] for start in starts]
    assert spots.by_chance(numbers, 4, 24) == pytest.approx((np.mean(likely), np.std(likely)))


def test_the_right_next_letters_go_on_better_than_others() -> None:
    letters, more = [3, 5, 2, 8], [1, 4, 7]
    numbers = said([symbol for letter in [*letters, *more] for symbol in (letter, 0, 0)])
    fit = Fit(STREAM)
    assert fit.of_more(numbers, letters, more, at_end=True) > 3 > 0 > fit.of_more(numbers, letters, [6, 6, 6], True)
    assert fit.of_more(numbers, more, letters, at_end=False) > 3
    assert fit.of_more(numbers, letters, [1], at_end=True) == NOT_THERE == fit.of_more(numbers[:6], letters, more, True)


def test_many_are_judged_about_as_one_by_one() -> None:
    letters = [3, 5, 2, 8, 1, 4, 7, 2]
    numbers, fit = said([symbol for letter in letters for symbol in (letter, 0, 0)]), Fit(STREAM)
    both = fit.of_many(numbers, [letters, letters[::-1]])
    assert both == pytest.approx([fit.stands_out(numbers, letters), fit.stands_out(numbers, letters[::-1])], abs=1.5)
